import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "Keys.js" as KeyData

Item {
    id: board
    required property string selected
    required property var mappings
    required property bool learning
    signal pick(string key)
    signal edit(string key, string gesture)
    readonly property bool narrow: width < 720
    readonly property int gap: narrow ? 5 : 9
    readonly property int rowHeight: width < 980 ? 54 : 63
    readonly property int step: rowHeight + gap
    readonly property int middle: Math.max(150, Math.min(width * .23, 250))
    readonly property real zoom: narrow ? .73 : Math.min(1.35, (middle-10)/180)
    readonly property var leftKeys: KeyData.layout.filter(k => k.left)
    readonly property var rightKeys: KeyData.layout.filter(k => !k.left)
    implicitHeight: narrow ? 270 + (leftKeys.length + rightKeys.length)*step : rightKeys.length*step
    function action(key, gesture) {
        if (key === "assistant") return "原生听写"
        let row = (mappings.gestures || {})[key] || {}
        let value = row[gesture] || ""
        return value && controller ? controller.keyLabel(value) : ""
    }

    Canvas {
        id: wires; z: 1; anchors.fill: parent; visible: !board.narrow
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections { target: board; function onSelectedChanged() { wires.requestPaint() } }
        onPaint: {
            let ctx = getContext("2d")
            ctx.reset()
            for (let k of KeyData.layout) {
                let col = k.left ? left : right
                let index = (k.left ? board.leftKeys : board.rightKeys).findIndex(v => v.key === k.key)
                let x = k.left ? col.x + col.width : col.x
                let y = col.y + index * board.step + board.rowHeight / 2
                let tx = pic.x + k.x * board.zoom, ty = pic.y + k.y * board.zoom
                let on = k.key === board.selected
                ctx.strokeStyle = on ? "#242426" : "#c7c7ca"
                ctx.lineWidth = on ? 1.7 : 1
                ctx.beginPath(); ctx.moveTo(x,y)
                ctx.bezierCurveTo((x+tx)/2,y,(x+tx)/2,ty,tx,ty); ctx.stroke()
                ctx.fillStyle=ctx.strokeStyle; ctx.beginPath(); ctx.arc(tx,ty,on ? 3.5 : 2,0,2*Math.PI); ctx.fill()
            }
        }
    }
    Remote {
        id: pic; width: 180; height: 350; scale: board.zoom; transformOrigin: Item.TopLeft
        x: (board.width - width*scale)/2; y: board.narrow ? 3 : (board.height-height*scale)/2
        selected: board.selected; onPicked: key => board.pick(key)
    }
    component Group: Column {
        id: group; z: 2
        required property var rows
        width: board.narrow ? board.width : (board.width-board.middle)/2
        spacing: board.gap
        Repeater {
            model: group.rows
            delegate: Rectangle {
                id: card
                required property var modelData
                readonly property string keyId: modelData.key
                readonly property bool active: board.selected === keyId
                width: group.width; height: board.rowHeight; radius: 14
                color: active ? "#f0f0f0" : "#ffffff"
                border.width: active ? 2 : 1; border.color: active ? "#29292b" : "#dedee0"
                RowLayout {
                    anchors.fill: parent; anchors.margins: 6; spacing: 5
                    Button {
                        id: nameButton
                        Layout.preferredWidth: Math.min(75, Math.max(45,card.width*.17))
                        Layout.fillHeight: true; padding: 1
                        background: Rectangle { radius: 9; color: card.active ? "#171719" : "#f0f0f1"; border.color: "#dedee0" }
                        contentItem: Text {
                            text: card.modelData.name; font.pixelSize: card.width < 340 ? 12 : 14; font.weight: Font.DemiBold
                            color: card.active ? "white" : "#19191b"; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                            fontSizeMode: Text.Fit; minimumPixelSize: 10
                        }
                        Accessible.name: card.modelData.name
                        onClicked: board.pick(card.keyId)
                    }
                    Repeater {
                        model: card.keyId === "assistant" ? ["voice"] : ["single","double","long"]
                        delegate: ColumnLayout {
                            id: cell
                            required property string modelData
                            readonly property string caption: ({"single":"单击","double":"双击","long":"长按","voice":"按住说话"})[modelData]
                            readonly property string value: board.action(card.keyId, modelData)
                            Layout.fillWidth: true; Layout.preferredWidth: 1; spacing: 1
                            Label {
                                Layout.fillWidth: true; text: cell.caption; color: "#65656a"; font.pixelSize: 12
                                horizontalAlignment: Text.AlignHCenter
                            }
                            Button {
                                id: slotButton
                                Layout.fillWidth: true; Layout.preferredHeight: board.rowHeight*.43; padding: 1
                                Accessible.name: card.modelData.name + "，" + cell.caption + "，" + (cell.value || "未设置")
                                enabled: !board.learning
                                background: Rectangle {
                                    color: cell.value || slotButton.hovered ? "#eeeef0" : "transparent"; radius: 6
                                    Canvas {
                                        anchors.fill: parent; visible: !cell.value
                                        onWidthChanged: requestPaint()
                                        onHeightChanged: requestPaint()
                                        onPaint: {
                                            let c=getContext("2d"); c.reset(); c.strokeStyle="#bababe"; c.setLineDash([4,3])
                                            c.roundedRect(.5,.5,width-1,height-1,6,6); c.stroke()
                                        }
                                    }
                                    border.width: slotButton.activeFocus ? 1 : 0; border.color: "#58585a"
                                }
                                contentItem: Text {
                                    text: cell.value || "未设置"; color: cell.value ? "#171719" : "#707075"
                                    horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                                    font.pixelSize: board.width < 980 ? 12 : 14; elide: Text.ElideRight
                                }
                                ToolTip.visible: hovered && cell.value.length > 6
                                ToolTip.text: cell.value
                                onClicked: board.edit(card.keyId, cell.modelData)
                            }
                        }
                    }
                }
            }
        }
    }
    Group { id: left; rows: board.leftKeys; y: board.narrow ? 265 : (board.height - height)/2 }
    Group { id: right; rows: board.rightKeys; anchors.right: parent.right; y: board.narrow ? left.y+left.height+board.gap : (board.height-height)/2 }
}
