//! 遥控器语音的实时降噪。只在蓝牙音频生产端运行。
use std::ffi::{c_int, c_void};
use std::path::Path;
use std::ptr::NonNull;

// 使用发行版的 SpeexDSP 1.x 运行库。参数定义见 speex_preprocess.h。
#[link(name = "libspeexdsp.so.1", kind = "dylib", modifiers = "+verbatim")]
unsafe extern "C" {
    fn speex_preprocess_state_init(frame_size: c_int, sampling_rate: c_int) -> *mut c_void;
    fn speex_preprocess_state_destroy(state: *mut c_void);
    fn speex_preprocess_ctl(state: *mut c_void, request: c_int, value: *mut c_void) -> c_int;
    fn speex_preprocess_run(state: *mut c_void, samples: *mut i16) -> c_int;
}

pub fn strength(path: &Path, address: &str) -> u8 {
    let value = std::fs::read(path).ok()
        .and_then(|bytes| serde_json::from_slice::<serde_json::Value>(&bytes).ok());
    let Some(profile) = value.as_ref().and_then(|v| v.get("profiles")).and_then(|v| v.get(address)) else {
        return 0;
    };
    if profile["denoise_enabled"].as_bool() != Some(true) {
        return 0;
    }
    profile["denoise_strength"].as_u64().filter(|v| *v <= 100).unwrap_or(50) as u8
}

pub struct Denoiser {
    state: NonNull<c_void>,
    frame: Vec<i16>,
    used: usize,
    primed: bool,
}

// 状态仅由一个音频生产者独占；允许随该任务在线程间移动，不跨线程共享。
unsafe impl Send for Denoiser {}

impl Denoiser {
    pub fn new(rate: u32, strength: u8) -> Option<Self> {
        if strength == 0 {
            return None;
        }
        let size = (rate / 100) as usize;
        let state = NonNull::new(unsafe { speex_preprocess_state_init(size as c_int, rate as c_int) })?;
        let filter = Self { state, frame: vec![0; size], used: 0, primed: false };
        let mut attenuation: c_int = -((i32::from(strength) * 24 + 50) / 100).max(1);
        const SET_NOISE_SUPPRESS: c_int = 18;
        let result = unsafe {
            speex_preprocess_ctl(state.as_ptr(), SET_NOISE_SUPPRESS, (&mut attenuation as *mut c_int).cast())
        };
        (result == 0).then_some(filter)
    }

    fn run(&mut self) {
        // frame 长度与创建 Speex 状态时的帧长相同。
        unsafe { speex_preprocess_run(self.state.as_ptr(), self.frame.as_mut_ptr()) };
    }

    pub fn process(&mut self, mut samples: &[i16], mut emit: impl FnMut(&mut [i16])) {
        while !samples.is_empty() {
            let count = samples.len().min(self.frame.len() - self.used);
            self.frame[self.used..self.used + count].copy_from_slice(&samples[..count]);
            self.used += count;
            samples = &samples[count..];
            if self.used == self.frame.len() {
                self.run();
                if self.primed {
                    emit(&mut self.frame);
                }
                self.primed = true;
                self.used = 0;
            }
        }
    }

    pub fn finish(mut self, mut emit: impl FnMut(&mut [i16])) {
        // 重叠窗有一帧延迟。补齐末帧，仅输出原录音对应的样本数。
        let last = self.used;
        if last > 0 {
            self.frame[last..].fill(0);
            self.run();
            if self.primed {
                emit(&mut self.frame);
            }
        }
        if last > 0 || self.primed {
            self.frame.fill(0);
            self.run();
            let count = if last == 0 { self.frame.len() } else { last };
            emit(&mut self.frame[..count]);
        }
    }
}

impl Drop for Denoiser {
    fn drop(&mut self) {
        unsafe { speex_preprocess_state_destroy(self.state.as_ptr()) };
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn filtered(input: &[i16], rate: u32, level: u8, chunk: usize) -> Vec<i16> {
        let mut result = Vec::new();
        let mut denoiser = Denoiser::new(rate, level).unwrap();
        for part in input.chunks(chunk) {
            denoiser.process(part, |samples| result.extend_from_slice(samples));
        }
        denoiser.finish(|samples| result.extend_from_slice(samples));
        result
    }

    #[test]
    fn preserves_partial_frames_and_resets_between_recordings() {
        for rate in [8000, 16000] {
            for size in [0, 1, 79, 80, 159, 160, 241, 960] {
                let samples: Vec<i16> = (0..size).map(|i| (i % 200 * 60) as i16).collect();
                let result = filtered(&samples, rate, 50, 256);
                assert_eq!(result.len(), size);
                assert_eq!(result, filtered(&samples, rate, 50, 43));
            }
        }
        assert!(Denoiser::new(16000, 0).is_none());
    }

    #[test]
    fn increasing_strength_reduces_stationary_noise() {
        let mut seed = 19u32;
        let samples: Vec<i16> = (0..48000).map(|_| {
            seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
            ((seed >> 20) as i16) - 2048
        }).collect();
        let power = |values: &[i16]| values[32000..].iter()
            .map(|v| f64::from(*v).powi(2)).sum::<f64>();
        let weak = power(&filtered(&samples, 16000, 25, 480));
        let strong = power(&filtered(&samples, 16000, 100, 480));
        assert!(weak < power(&samples));
        assert!(strong < weak * 0.5);
    }
}
