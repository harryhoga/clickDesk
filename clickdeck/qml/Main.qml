import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as Files
import "Keys.js" as LayoutData

ApplicationWindow {
    id: win
    visible: true
    width: 1180; height: 820; minimumWidth: 570; minimumHeight: 440
    title: "咔嗒 · ClickDeck"
    font.pixelSize: 14
    color: "#f6f6f6"
    palette.window: "#f6f6f6"; palette.windowText: "#202022"; palette.text: "#202022"
    palette.buttonText: "#202022"; palette.base: "#ffffff"; palette.button: "#eeeeef"
    palette.highlight: "#333335"; palette.highlightedText: "#ffffff"
    readonly property color accent: "#222224"
    readonly property bool working: controller ? controller.busy : true
    readonly property var s: controller ? controller.snapshot : ({})
    readonly property var profile: s.profile || ({})
    readonly property var audio: s.audio || ({})
    readonly property var mapping: s.mapping || ({})
    readonly property var devices: s.devices || []
    readonly property var current: devices.find(d => d.id === s.selected) || ({})
    property int page: 0
    property string selectedKey: "back"
    property string note: ""
    property string confirmOp
    property var confirmData: ({})
    property string confirmText
    property string captureMode
    property string selectedGesture: "single"
    readonly property var gestureNames: ({"single":"单击", "double":"双击", "long":"长按"})
    readonly property bool canEditMappings: !!s.nativeGesturesOnly && !!s.selected && s.session === "x11" && !s.learning && !working
    readonly property string mappingStatus: s.selected && !s.nativeGesturesOnly ? "请升级并重启咔嗒后台" :
                                            (mapping.status || "等待遥控器连接")
    property int learnSequence: 0
    property var pendingLearn: null
    function startLearning(key, gesture) {
        const request = Date.now().toString() + "-" + (++learnSequence)
        pendingLearn = gesture ? {request:request, key:key, gesture:gesture, address:s.selected} : null
        act("learn", {key:key, request:request})
    }
    function finishLearning() {
        const pending = pendingLearn
        if (!pending || working || s.learnRequest !== pending.request || s.learning) return
        pendingLearn = null
        if (s.learnSucceeded && active && page === 1 && s.selected === pending.address &&
            selectedKey === pending.key && selectedGesture === pending.gesture)
            capture("mapping")
    }
    function editGesture(key, gesture) {
        if (s.learning || working) return
        choose(key)
        if (key === "assistant") return
        selectedGesture = gesture
        if (!s.selected) { navigate(0); note = "请先选择遥控器"; return }
        if (!canEditMappings) { note = mappingStatus; return }
        if ((mapping.keys || []).indexOf(key) < 0) { startLearning(key, gesture); return }
        capture("mapping")
    }
    property string draft: ""
    readonly property string selectedName: LayoutData.layout.find(k => k.key === selectedKey).name
    function act(op, data) { controller.act(op, JSON.stringify(data || {})) }
    function confirm(op, detail, data) {
        confirmOp = op; confirmText = detail; confirmData = data || {}; prompt.open()
    }
    onPageChanged: if (scroll.contentItem) scroll.contentItem.contentY = 0
    function navigate(i) {
        page = i
        if (i === 1 && s.selected && !win.working) act("mapping")
    }
    function choose(key) {
        if (s.learning) return
        selectedKey = key
        if (key === "assistant") navigate(2)
    }
    function capture(mode) {
        if (!controller.grabRecorderKeyboard(win, true)) {
            note = "无法独占键盘。请关闭其他菜单或快捷键录入窗口，再点「录入快捷键」。"
            return
        }
        captureMode = mode; draft = ""; act("record"); recorder.open()
    }
    onActiveChanged: if (!active) {
        pendingLearn = null
        if (recorder.visible) recorder.close()
    }
    onClosing: if (recorder.visible) recorder.close()
    Connections {
        target: controller
        function onChanged() { Qt.callLater(win.finishLearning) }
        function onBusyChanged() { Qt.callLater(win.finishLearning) }
        function onActionFailed(op) { if (op === "learn") win.pendingLearn = null }
        function onFeedback(msg) { win.note = msg }
        function onExtendedPressed(value) { if (recorder.opened && captureMode === "mapping") draft = value }
    }

    RowLayout {
        anchors.fill: parent; spacing: 0
        Rectangle {
            Layout.fillHeight: true; Layout.preferredWidth: win.width < 740 ? 65 : 92
            color: "#ffffff"; border.color: "#e3e3e5"
            ColumnLayout {
                anchors.fill: parent; anchors.margins: 3; spacing: 3
                Image { Layout.alignment: Qt.AlignHCenter; Layout.topMargin: 16; Layout.bottomMargin: 20
                    source: "clickdeck.svg"; sourceSize.width: 30; sourceSize.height: 30 }
                Repeater {
                    model: ["设备","按键","语音"]
                    delegate: Button {
                        id: nav
                        required property string modelData
                        required property int index
                        Layout.fillWidth: true; implicitHeight: 68; flat: true
                        Accessible.name: modelData
                        background: Rectangle {
                            color: nav.hovered ? "#f3f3f4" : "transparent"
                            Rectangle { visible: page === nav.index; width: 3; height: 34; anchors.verticalCenter: parent.verticalCenter; color: "#171717"; radius: 2 }
                        }
                        contentItem: Column {
                            spacing: 3
                            Canvas {
                                width: 24; height: 24; anchors.horizontalCenter: parent.horizontalCenter
                                onPaint: {
                                    let c=getContext("2d"); c.reset(); c.lineWidth=1.7; c.strokeStyle="#303032"; c.lineCap="round"
                                    if (nav.index===0) {
                                        c.beginPath(); c.roundedRect(2,8,11,7,3,3); c.stroke()
                                        c.beginPath(); c.roundedRect(11,8,11,7,3,3); c.stroke()
                                    } else if (nav.index===1) {
                                        c.beginPath(); c.roundedRect(2,5,20,14,3,3); c.stroke()
                                        for(let y of [9,12]) for(let x of [6,10,14,18]) c.fillRect(x-1,y-1,1.7,1.7)
                                        c.fillRect(7,15,10,1.5)
                                    } else {
                                        c.beginPath(); c.roundedRect(9,2,6,13,3,3); c.stroke()
                                        c.beginPath(); c.arc(12,11,7,0,Math.PI); c.moveTo(12,18); c.lineTo(12,22); c.stroke()
                                    }
                                }
                            }
                            Label { width: parent.width; text: nav.modelData; font.pixelSize: 14; font.bold: page === nav.index; horizontalAlignment: Text.AlignHCenter }
                        }
                        onClicked: navigate(index)
                    }
                }
                Item { Layout.fillHeight: true }
                Rectangle {
                    visible: current.battery >= 0; Layout.alignment: Qt.AlignHCenter; Layout.bottomMargin: 12
                    implicitWidth: 46; implicitHeight: 46; radius: 23; border.width: 3; border.color: "#438349"
                    Label { anchors.centerIn: parent; text: current.battery + "%"; font.pixelSize: 12 }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            Layout.margins: win.width < 740 ? 10 : 22; spacing: 12
            Label { text: "ClickDeck"; font.weight: Font.DemiBold; font.pixelSize: 14; color: "#545458" }
            RowLayout {
                Layout.fillWidth: true; spacing: 14
                Label { text: ["设备","按键映射","语音"][page]; font.pixelSize: 36; font.bold: true }
                Label { visible: win.width > 780; text: ["遥控器、服务与启动设置", "为每个按键设置动作", "音频通路与助理键"][page]; font.pixelSize: 16; color: "#66666b" }
                Item { Layout.fillWidth: true }
                ToolButton {
                    visible: page === 1; text: "◎  " + (profile.layout || "全局")
                    Accessible.name: "选择按键方案"; enabled: canEditMappings; onClicked: layoutsMenu.open()
                    Menu {
                        id: layoutsMenu
                        Repeater { model: Array.from(new Set(["全局"].concat(Object.keys(profile.layouts || {}), [profile.layout || "全局"])))
                            MenuItem { required property string modelData; text: modelData; checkable: true; checked: modelData === (profile.layout || "全局")
                                onTriggered: act("layout", {name:modelData}) } }
                    }
                }
                ToolButton { visible: page === 1; text: "＋"; Accessible.name: "新建按键方案"; enabled: canEditMappings; onClicked: layoutDialog.open() }
                PageButton { visible: page !== 1; text: "重新检查"; enabled: !win.working; onClicked: act("refresh") }
            }
            ScrollView {
                id: scroll
                Layout.fillWidth: true; Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                ColumnLayout {
                    width: scroll.availableWidth
                    spacing: 12
                    DevicePage { visible: page === 0; app: win }
                    MappingBoard {
                        visible: page === 1; Layout.fillWidth: true
                        selected: selectedKey; mappings: mapping; learning: !!s.learning || win.working
                        onPick: key => choose(key)
                        onEdit: (key, gesture) => editGesture(key, gesture)
                    }
                    VoicePage { visible: page === 2; app: win }
                    SectionTitle { visible: page !== 1; text: "诊断" }
                    Panel {
                        visible: page !== 1
                        SettingRow {
                            title: "听写事件"; detail: (s.events || []).slice(-1)[0] || "尚未收到助理键事件"
                            PageButton { text: history.checked ? "收起记录" : "查看记录"; id: history; checkable: true }
                        }
                        Label { visible: history.checked; text: (s.events || []).slice(-6).join("\n") || "暂无记录"
                            color: "#626268"; Layout.fillWidth: true; wrapMode: Text.Wrap }
                        Rectangle { visible: recoveryRow.visible; Layout.fillWidth: true; implicitHeight: 1; color: "#e5e5e7" }
                        SettingRow {
                            id: recoveryRow
                            readonly property bool hasBlueman: !!s.canRestartBlueman
                            readonly property bool withAudio: !!audio.source && (audio.state === "connected" ||
                                      (audio.state === "disconnected" && !!current.connected))
                            visible: hasBlueman || !!audio.source
                            title: hasBlueman ? "蓝牙与音频" : "音频服务"
                            detail: hasBlueman ? "配对确认框或麦克风异常时使用。请先松开助理键。" : "麦克风异常时，可松开助理键后重启。"
                            PageButton {
                                objectName: "recoveryButton"
                                text: recoveryRow.hasBlueman ? (recoveryRow.withAudio ? "重启配对助手和音频" : "重启蓝牙配对助手") : "重启遥控器音频"
                                enabled: !win.working && (recoveryRow.withAudio || (recoveryRow.hasBlueman &&
                                         audio.state !== "streaming" && audio.state !== "opening"))
                                onClicked: {
                                    if (recoveryRow.hasBlueman)
                                        controller.restartWithBlueman(recoveryRow.withAudio, s.selected || "")
                                    else
                                        confirm("restart_audio", "遥控器麦克风会短暂中断。若它原本是默认输入，将在重新连接后恢复。")
                                }
                            }
                        }
                    }
                }
            }
            Label {
                visible: page === 1 && (!!s.learning || !!s.learnMessage && s.learnKey === selectedKey)
                text: s.learning ? "请在 8 秒内按下遥控器上的「" + selectedName + "」。" : (s.learnMessage || "")
                wrapMode: Text.Wrap; Layout.fillWidth: true
            }
            GridLayout {
                visible: page === 1; Layout.fillWidth: true; columns: win.width < 780 ? 3 : 6; rowSpacing: 2; columnSpacing: 5
                Button { text: s.learning ? "取消检测" : "检测按键"; enabled: (canEditMappings || (!!s.learning && !win.working)) && selectedKey !== "assistant"
                    onClicked: s.learning ? act("cancel_learn") : startLearning(selectedKey, "") }
                ToolButton { text: "恢复默认"; enabled: canEditMappings; onClicked: confirm("gesture_set","清空当前方案的自定义动作，未映射的按键按原样传递。",{actions:{}}) }
                ToolButton { text: "导入/导出"; enabled: canEditMappings; onClicked: filesMenu.open()
                    Menu { id: filesMenu
                        MenuItem { text: "导入到当前方案…"; onTriggered: importFile.open() }
                        MenuItem { text: "导出当前方案…"; onTriggered: exportFile.open() }
                    }
                }
                ToolButton { text: "撤销"; enabled: canEditMappings && !!mapping.undo; onClicked: act("undo") }
                Item { visible: win.width >= 780; Layout.fillWidth: true }
                Label { text: mappingStatus; color: "#545458"; wrapMode: Text.Wrap; Layout.maximumWidth: win.width * 0.3 }
            }
            Label { text: s.error || note; visible: text !== ""; wrapMode: Text.Wrap; Layout.fillWidth: true }
        }
    }
    Files.FileDialog { id: importFile; title: "导入按键方案"; nameFilters: ["按键方案 (*.json)"]; onAccepted: controller.layoutFile(selectedFile, false) }
    Files.FileDialog { id: exportFile; title: "导出按键方案"; fileMode: Files.FileDialog.SaveFile; defaultSuffix: "json"; onAccepted: controller.layoutFile(selectedFile, true) }
    Dialog {
        id: layoutDialog; anchors.centerIn: parent; modal: true; title: "从当前方案新建"; standardButtons: Dialog.Ok | Dialog.Cancel
        TextField { id: layoutName; placeholderText: "方案名称"; maximumLength: 32 }
        onOpened: { layoutName.clear(); layoutName.forceActiveFocus() }
        onAccepted: act("layout",{name:layoutName.text, create:true})
    }
    Dialog {
        objectName: "learningDialog"; anchors.centerIn: parent; modal: true
        visible: !!pendingLearn && s.learnRequest === pendingLearn.request && !!s.learning
        title: "正在检测「" + selectedName + "」"; closePolicy: Popup.NoAutoClose
        ColumnLayout {
            Label { text: "请在 8 秒内按一次遥控器上的「" + selectedName + "」。" }
            Button { text: "取消检测"; enabled: !win.working
                onClicked: { pendingLearn = null; act("cancel_learn") } }
        }
    }
    Dialog {
        id: prompt; anchors.centerIn: parent; width: Math.min(420, win.width-40); modal: true
        title: "确认更改"; standardButtons: Dialog.Ok | Dialog.Cancel
        Label { width: parent.width; text: confirmText; wrapMode: Text.Wrap }
        onAccepted: act(confirmOp, confirmData)
    }
    Dialog {
        id: recorder; objectName: "shortcutRecorder"; anchors.centerIn: parent; width: Math.min(420, win.width-40); modal: true
        title: captureMode === "voice" ? "录入听写快捷键" : selectedName + "  ·  " + gestureNames[selectedGesture]; closePolicy: Popup.NoAutoClose
        ColumnLayout {
            width: parent.width
            FocusScope {
                id: captureField; Layout.fillWidth: true; implicitHeight: 56; focus: true
                Label { anchors.centerIn: parent; text: draft && controller ? controller.keyLabel(draft) : "在键盘上按下快捷键…"; font.pixelSize: 20 }
                Keys.onShortcutOverride: event => { event.accepted = true }
                Keys.onPressed: event => {
                    if (!event.isAutoRepeat) draft = controller.shortcut(event.key, event.modifiers, event.nativeScanCode)
                    event.accepted = true
                }
            }
            RowLayout {
                Button {
                    text: "保存"; enabled: !!draft && !win.working
                    onClicked: {
                        recorder.close()
                        if (captureMode === "voice") act("shortcut",{shortcut:draft})
                        else act("apply",{key:selectedKey, shortcut:draft, gesture:selectedGesture})
                    }
                }
                Button { text: "清除"; visible: captureMode === "mapping"
                    onClicked: { recorder.close(); act("apply",{key:selectedKey, gesture:selectedGesture, shortcut:""}) } }
                Button { text: "取消"; onClicked: recorder.close() }
            }
        }
        onOpened: {
            captureField.forceActiveFocus()
            if (captureMode === "mapping") controller.watchExtendedKeys(win)
        }
        onAboutToHide: {
            controller.grabRecorderKeyboard(win, false)
            controller.endRecording()
        }
        Timer { interval: 55000; running: recorder.opened; onTriggered: recorder.close() }
    }
}
