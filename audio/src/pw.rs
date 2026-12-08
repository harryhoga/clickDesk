//! PipeWire virtual audio source.
//!
//! 蓝牙线程写入有容量上限的 PCM 队列，PipeWire 线程按需取样。
//!
//! Uses `MainLoopRc` so the shutdown handler can clone the mainloop reference,
//! and normal Rust drop order handles teardown after `mainloop.run()` returns.

use std::io;
use std::collections::VecDeque;
use std::sync::{Arc, Mutex};

use crate::atvv::AudioOutput;
use crate::protocol::types::AudioFrame;

use pipewire::context::ContextRc;
use pipewire::keys;
use pipewire::main_loop::MainLoopRc;
use pipewire::properties::properties;
use pipewire::spa::param::audio::{AudioFormat, AudioInfoRaw};
use pipewire::spa::param::ParamType;
use pipewire::spa::pod::serialize::PodSerializer;
use pipewire::spa::pod::{Object, Pod, Value};
use pipewire::spa::utils::{Direction, SpaTypes};
use pipewire::stream::{Stream, StreamFlags, StreamRc};
use pipewire::types::ObjectType;

/// Number of audio channels (mono).
const CHANNELS: u32 = 1;

/// Size of one sample in bytes (i16 = 2 bytes).
const SAMPLE_SIZE: usize = std::mem::size_of::<i16>();

// 与原来的 PipeWire 待播放窗口相同，16 kHz 时最多保留半秒。
const MAX_PENDING: usize = 8000;

struct Pending {
    samples: VecDeque<i16>,
    dropped: usize,
}

pub struct PcmBuffer {
    pending: Mutex<Pending>,
}

impl PcmBuffer {
    pub fn new() -> Self {
        Self {
            pending: Mutex::new(Pending {
                samples: VecDeque::with_capacity(MAX_PENDING),
                dropped: 0,
            }),
        }
    }

    fn push(&self, samples: &[i16]) {
        let mut pending = self.pending.lock().unwrap();
        let overflow = (pending.samples.len() + samples.len()).saturating_sub(MAX_PENDING);
        let discard_old = overflow.min(pending.samples.len());
        pending.samples.drain(..discard_old);
        pending.samples.extend(&samples[overflow - discard_old..]);
        pending.dropped = pending.dropped.saturating_add(overflow);
    }

    fn fill(&self, output: &mut [u8]) -> usize {
        // 实时回调不等锁，生产者正在写入时本次输出静音，稍后再取样。
        let Ok(mut pending) = self.pending.try_lock() else {
            output.fill(0);
            return 0;
        };
        let count = (output.len() / SAMPLE_SIZE).min(pending.samples.len());
        for (sample, dst) in pending.samples.drain(..count).zip(output.chunks_exact_mut(SAMPLE_SIZE)) {
            dst.copy_from_slice(&sample.to_le_bytes());
        }
        output[count * SAMPLE_SIZE..].fill(0);
        std::mem::take(&mut pending.dropped)
    }
}

pub struct RemoteAudio<'a> {
    buffer: Arc<PcmBuffer>,
    gain_linear: f32,
    rate: u32,
    settings: Option<&'a std::path::Path>,
    address: String,
    filter: Option<crate::denoise::Denoiser>,
}

impl<'a> RemoteAudio<'a> {
    pub fn new(buffer: Arc<PcmBuffer>, gain: f32, rate: u32, settings: Option<&'a std::path::Path>, address: String) -> Self {
        Self { buffer, gain_linear: 10f32.powf(gain / 20.0), rate, settings, address, filter: None }
    }
}

impl AudioOutput for RemoteAudio<'_> {
    fn begin_stream(&mut self) {
        {
            let mut pending = self.buffer.pending.lock().unwrap();
            pending.samples.clear();
            pending.dropped = 0;
        }
        let strength = self.settings.map_or(0, |p| crate::denoise::strength(p, &self.address));
        self.filter = crate::denoise::Denoiser::new(self.rate, strength);
        if strength > 0 && self.filter.is_none() {
            tracing::warn!("降噪初始化失败，本次使用原声");
        }
    }

    async fn write_frame(&mut self, mut frame: AudioFrame) {
        crate::adpcm::declip(&mut frame.samples);
        crate::adpcm::lowpass(&mut frame.samples);
        if let Some(filter) = &mut self.filter {
            let gain = self.gain_linear;
            let buffer = &self.buffer;
            filter.process(&frame.samples, |samples| {
                crate::adpcm::apply_gain_linear(samples, gain);
                buffer.push(samples);
            });
        } else {
            crate::adpcm::apply_gain_linear(&mut frame.samples, self.gain_linear);
            self.buffer.push(&frame.samples);
        }
    }

    fn end_stream(&mut self) {
        if let Some(filter) = self.filter.take() {
            filter.finish(|samples| {
                crate::adpcm::apply_gain_linear(samples, self.gain_linear);
                self.buffer.push(samples);
            });
        }
    }
}

/// Signal to shut down the PipeWire source cleanly.
#[derive(Debug)]
pub struct Shutdown;

/// Run the PipeWire audio source on the current thread (blocking).
///
/// Reads decoded PCM frames from `audio` and pushes them to PipeWire as a
/// virtual microphone. Returns when `shutdown_rx` receives a [`Shutdown`] message.
///
/// Call from a dedicated `std::thread::spawn`.
pub fn run_pw_source(
    audio: Arc<PcmBuffer>,
    sample_rate: u32,
    node_name: &str,
    node_description: &str,
    shutdown_rx: pipewire::channel::Receiver<Shutdown>,
    consumer_tx: Option<tokio::sync::mpsc::Sender<crate::consumer::ConsumerEvent>>,
) -> Result<(), pipewire::Error> {
    pipewire::init();

    let mainloop = MainLoopRc::new(None)?;

    // Shared slot for the stream - set after creation, used by shutdown handler.
    let stream_slot: std::rc::Rc<std::cell::RefCell<Option<StreamRc>>> =
        std::rc::Rc::new(std::cell::RefCell::new(None));
    let _receiver = shutdown_rx.attach(mainloop.loop_(), {
        let mainloop = mainloop.clone();
        let stream_slot = stream_slot.clone();
        move |_: Shutdown| {
            tracing::info!("PipeWire source shutting down");
            // Disconnect stream while mainloop is alive (cpal pattern).
            if let Some(stream) = stream_slot.borrow().as_ref() {
                let _ = stream.disconnect();
            }
            mainloop.quit();
        }
    });

    let context = ContextRc::new(&mainloop, None)?;
    let core = context.connect_rc(None)?;
    let core_clone = core.clone(); // Keep a clone for registry creation later

    let stream = StreamRc::new(
        core,
        node_name,
        properties! {
            *keys::MEDIA_TYPE => "Audio",
            *keys::MEDIA_CATEGORY => "Capture",
            *keys::MEDIA_CLASS => "Audio/Source",
            *keys::MEDIA_ROLE => "Communication",
            *keys::NODE_NAME => node_name,
            *keys::NODE_DESCRIPTION => node_description,
        },
    )?;

    // Give the shutdown handler a reference to the stream.
    *stream_slot.borrow_mut() = Some(stream.clone());

    // Track our PipeWire node ID once the stream reaches Paused/Streaming.
    let our_node_id: std::rc::Rc<std::cell::Cell<u32>> =
        std::rc::Rc::new(std::cell::Cell::new(u32::MAX));

    let _listener = stream
        .add_local_listener_with_user_data(())
        .state_changed({
            let our_node_id = our_node_id.clone();
            let stream_for_id = stream.clone();
            move |_, _, old, new| {
                tracing::debug!("PipeWire stream state: {old:?} -> {new:?}");
                if matches!(
                    new,
                    pipewire::stream::StreamState::Paused
                        | pipewire::stream::StreamState::Streaming
                ) {
                    let id = stream_for_id.node_id();
                    if id != u32::MAX {
                        our_node_id.set(id);
                        tracing::debug!("PipeWire node ID: {id}");
                    }
                }
            }
        })
        .process(move |stream: &Stream, _| {
            let Some(mut pw_buf) = stream.dequeue_buffer() else {
                return;
            };

            let requested = pw_buf.requested() as usize;

            let Some(pw_data) = pw_buf.datas_mut().first_mut() else {
                return;
            };

            let Some(slice) = pw_data.data() else {
                return;
            };

            let buf_capacity = slice.len() / SAMPLE_SIZE;
            let max_samples = if requested > 0 {
                buf_capacity.min(requested)
            } else {
                buf_capacity
            };

            let dropped = audio.fill(&mut slice[..max_samples * SAMPLE_SIZE]);
            if dropped > 0 {
                tracing::warn!("audio buffer overflow: dropped {dropped} samples");
            }

            let chunk = pw_data.chunk_mut();
            *chunk.offset_mut() = 0;
            *chunk.stride_mut() = SAMPLE_SIZE as i32;
            *chunk.size_mut() = (max_samples * SAMPLE_SIZE) as u32;
        })
        .register()?;

    // Build the SPA audio format pod for format negotiation.
    let mut audio_info = AudioInfoRaw::new();
    audio_info.set_format(AudioFormat::S16LE);
    audio_info.set_rate(sample_rate);
    audio_info.set_channels(CHANNELS);

    let mut position = [0u32; 64];
    position[0] = pipewire::spa::sys::SPA_AUDIO_CHANNEL_MONO;
    audio_info.set_position(position);

    let obj = Object {
        type_: SpaTypes::ObjectParamFormat.as_raw(),
        id: ParamType::EnumFormat.as_raw(),
        properties: audio_info.into(),
    };
    let values: Vec<u8> =
        PodSerializer::serialize(io::Cursor::new(Vec::new()), &Value::Object(obj))
            .expect("failed to serialize audio format pod")
            .0
            .into_inner();

    let mut params = [Pod::from_bytes(&values).expect("invalid pod bytes")];

    stream.connect(
        Direction::Output,
        None,
        StreamFlags::AUTOCONNECT | StreamFlags::MAP_BUFFERS | StreamFlags::RT_PROCESS,
        &mut params,
    )?;

    tracing::info!(
        "PipeWire source running ({}kHz S16LE mono)",
        sample_rate / 1000
    );

    // Registry link monitoring for --mic-on-demand.
    //
    // Tracks PipeWire Link objects that connect to our stream node. Excludes
    // passive links (pavucontrol peak meters, level meters) so they don't
    // trigger mic open or hold it open.
    //
    // Detection uses bound Link proxies: the registry global props don't include
    // `link.passive`, but the Link proxy's `info` event does. When a link to our
    // node appears, we bind its proxy and wait for the info callback to determine
    // if it's passive. This handles the race where link globals arrive before
    // their full properties are available.
    //
    // Detection: for each link to our node, we bind the OTHER node's proxy and
    // check its full info properties for `node.want-driver == "true"`. The
    // registry global only shows a subset of node properties; the bound Node
    // proxy's `info` event includes everything — specifically `stream.monitor`
    // which is set on peak detect streams (pavucontrol) but not real consumers.
    #[allow(clippy::type_complexity)]
    let (_registry, _registry_listener, _proxies) = if let Some(consumer_tx) = consumer_tx {
        let registry = core_clone.get_registry_rc()?;

        // Links to our node: link_id → other_node_id.
        let our_links: std::rc::Rc<std::cell::RefCell<std::collections::HashMap<u32, u32>>> =
            std::rc::Rc::new(std::cell::RefCell::new(std::collections::HashMap::new()));
        // Whether each Stream/Input/Audio node is a monitor (from bound Node info).
        // true = monitor (don't count), false = real consumer.
        // Nodes not yet in the map haven't received info yet — treated as "not
        // monitor" so real consumers work before info arrives.
        let node_is_monitor: std::rc::Rc<std::cell::RefCell<std::collections::HashMap<u32, bool>>> =
            std::rc::Rc::new(std::cell::RefCell::new(std::collections::HashMap::new()));
        // Last emitted consumer count (to avoid duplicate events).
        let last_count: std::rc::Rc<std::cell::Cell<u32>> =
            std::rc::Rc::new(std::cell::Cell::new(0));
        // Bound proxies (must stay alive): link proxies + node proxies with listeners.
        let proxies: std::rc::Rc<
            std::cell::RefCell<std::collections::HashMap<u32, Box<dyn std::any::Any>>>,
        > = std::rc::Rc::new(std::cell::RefCell::new(std::collections::HashMap::new()));

        // Count links where the other node is NOT a monitor. Emit Changed if count changed.
        let recount = {
            let our_links = our_links.clone();
            let node_is_monitor = node_is_monitor.clone();
            let last_count = last_count.clone();
            let consumer_tx = consumer_tx.clone();
            move || {
                let links = our_links.borrow();
                let monitors = node_is_monitor.borrow();
                let count = links
                    .values()
                    .filter(|other_node| monitors.get(other_node) != Some(&true))
                    .count() as u32;
                if count != last_count.get() {
                    last_count.set(count);
                    tracing::debug!("PipeWire consumer count: {count}");
                    if let Err(e) =
                        consumer_tx.try_send(crate::consumer::ConsumerEvent::Changed(count))
                    {
                        tracing::warn!("Consumer event dropped: {e}");
                    }
                }
            }
        };

        let listener = registry
            .add_listener_local()
            .global({
                let our_node_id = our_node_id.clone();
                let our_links = our_links.clone();
                let node_is_monitor = node_is_monitor.clone();
                let proxies = proxies.clone();
                let registry = registry.clone();
                let recount = recount.clone();
                move |global| {
                    match global.type_ {
                        ObjectType::Node => {
                            // Bind Stream/Input/Audio nodes to get their full info.
                            let is_audio_input =
                                global.props.as_ref().and_then(|p| p.get("media.class"))
                                    == Some("Stream/Input/Audio");
                            if !is_audio_input {
                                return;
                            }
                            let node_id = global.id;
                            let Ok(node) = registry.bind::<pipewire::node::Node, _>(global) else {
                                return;
                            };
                            let node_listener = node
                                .add_listener_local()
                                .info({
                                    let node_is_monitor = node_is_monitor.clone();
                                    let recount = recount.clone();
                                    move |info| {
                                        let is_monitor =
                                            info.props().and_then(|p| p.get("stream.monitor"))
                                                == Some("true");
                                        let mut map = node_is_monitor.borrow_mut();
                                        let was_monitor =
                                            map.get(&node_id).copied().unwrap_or(false);
                                        if is_monitor && !was_monitor {
                                            // Sticky: once classified as monitor, stays monitor.
                                            // stream.monitor flickers during PW reconfiguration
                                            // but a peak detect stream never becomes a real consumer.
                                            tracing::debug!(
                                                "PipeWire node (id={node_id}) classified as monitor"
                                            );
                                            map.insert(node_id, true);
                                            drop(map);
                                            recount();
                                        } else if let std::collections::hash_map::Entry::Vacant(e) =
                                            map.entry(node_id)
                                        {
                                            // First info: not a monitor stream.
                                            e.insert(false);
                                            drop(map);
                                            recount();
                                        }
                                    }
                                })
                                .register();
                            proxies
                                .borrow_mut()
                                .insert(node_id, Box::new((node, node_listener)));
                        }
                        ObjectType::Link => {
                            let our_id = our_node_id.get();
                            if our_id == u32::MAX {
                                return;
                            }
                            let Some(props) = &global.props else {
                                return;
                            };
                            let output_node = props
                                .get("link.output.node")
                                .and_then(|v| v.parse::<u32>().ok());
                            let input_node = props
                                .get("link.input.node")
                                .and_then(|v| v.parse::<u32>().ok());
                            if output_node != Some(our_id) && input_node != Some(our_id) {
                                return;
                            }
                            let other_node = if output_node == Some(our_id) {
                                input_node
                            } else {
                                output_node
                            };
                            let Some(other_id) = other_node else { return };

                            let link_id = global.id;
                            tracing::debug!(
                                "PipeWire link to our node (id={link_id}, other_node={other_id})"
                            );
                            our_links.borrow_mut().insert(link_id, other_id);
                            // Recount — if node info is already cached, this will
                            // immediately include or exclude the link. If not yet
                            // cached, the node's info callback will trigger recount.
                            recount();
                        }
                        _ => {}
                    }
                }
            })
            .global_remove({
                let our_links = our_links.clone();
                let node_is_monitor = node_is_monitor.clone();
                let proxies = proxies.clone();
                let recount = recount.clone();
                move |id| {
                    proxies.borrow_mut().remove(&id);
                    let had_link = our_links.borrow_mut().remove(&id).is_some();
                    let had_node = node_is_monitor.borrow_mut().remove(&id).is_some();
                    if had_link || had_node {
                        recount();
                    }
                }
            })
            .register();

        (Some(registry), Some(listener), Some(proxies))
    } else {
        (None, None, None)
    };

    // Block until quit.
    mainloop.run();

    // Follow cpal's exact drop pattern: explicitly drop listener and context
    // first, let stream, _receiver, and mainloop drop at function scope end.
    // Do NOT call pipewire::deinit() - it's process-global and we may create
    // another PW thread on reconnect.
    drop(_listener);
    drop(context);

    tracing::info!("PipeWire source stopped");
    Ok(())
}

#[cfg(test)]
mod buffer_tests {
    use super::*;

    #[test]
    fn new_stream_discards_previous_unread_audio() {
        let audio = Arc::new(PcmBuffer::new());
        for _ in 0..300 {
            audio.push(&[17; 480]);
        }
        RemoteAudio::new(audio.clone(), 0.0, 16000, None, String::new()).begin_stream();
        audio.push(&[3, -7]);
        let mut output = [0xff; 8];
        assert_eq!(audio.fill(&mut output), 0);
        assert_eq!(output, [3, 0, 249, 255, 0, 0, 0, 0]);
    }

    #[tokio::test]
    async fn denoise_settings_are_per_device_and_reloaded_on_next_press() {
        let path = std::env::temp_dir().join(format!("clickdeck-filter-test-{}.json", std::process::id()));
        let audio = Arc::new(PcmBuffer::new());
        let mut producer = RemoteAudio::new(audio.clone(), 0.0, 16000, Some(&path), "A".into());
        let frame = AudioFrame {
            seq: 0, codec: crate::protocol::types::Codec::Adpcm16kHz, samples: vec![700; 219],
        };
        for (config, enabled) in [
            (r#"{"profiles":{"B":{"denoise_enabled":true}}}"#, false),
            (r#"{"profiles":{"A":{"denoise_enabled":true,"denoise_strength":70}}}"#, true),
            (r#"{"profiles":{"A":{"denoise_enabled":false,"denoise_strength":70}}}"#, false),
        ] {
            std::fs::write(&path, config).unwrap();
            producer.begin_stream();
            assert_eq!(producer.filter.is_some(), enabled);
            producer.write_frame(frame.clone()).await;
            producer.end_stream();
            let pending = audio.pending.lock().unwrap();
            assert_eq!(pending.samples.len(), frame.samples.len());
            assert_eq!(pending.samples.iter().all(|&s| s == 700), !enabled);
        }
        std::fs::remove_file(path).unwrap();
    }

    #[test]
    fn suspended_reader_retains_only_the_latest_samples_in_order() {
        let audio = PcmBuffer::new();
        let samples: Vec<i16> = (0..MAX_PENDING as i16 + 5).collect();
        audio.push(&[42; 12]);
        audio.push(&samples);
        audio.push(&[90, 91]);
        let mut output = vec![0; MAX_PENDING * SAMPLE_SIZE];
        assert_eq!(audio.fill(&mut output), 19);
        let decoded: Vec<_> = output.chunks_exact(2)
            .map(|bytes| i16::from_le_bytes([bytes[0], bytes[1]]))
            .collect();
        assert_eq!(&decoded[..MAX_PENDING - 2], &samples[7..]);
        assert_eq!(&decoded[MAX_PENDING - 2..], &[90, 91]);
        assert_eq!(audio.fill(&mut output), 0);
        assert!(output.iter().all(|&byte| byte == 0));
    }
}
