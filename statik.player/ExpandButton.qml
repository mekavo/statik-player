import QtQuick
import qs.Ui
import qs.Commons

Button {
  id: expandControl
  required property string appName
  property bool minimized: false
  signal requested()
  width: Style.space(32)
  height: width
  horizontalPadding: 0
  verticalPadding: 0
  Item {
    anchors.centerIn: parent
    width: Style.space(16)
    height: width
    Repeater {
      model: 4
      Item {
        required property int index
        anchors.fill: parent
        rotation: index * 90
        Rectangle {
          width: parent.width * 0.375
          height: parent.height / 10
          color: expandControl.foreground
        }
        Rectangle {
          width: parent.width / 10
          height: parent.height * 0.375
          color: expandControl.foreground
        }
      }
    }
  }
  tooltipText: (minimized ? "Restore " : "Open ") + appName
  Accessible.name: tooltipText
  focusable: true
  foreground: accent
  background: Qt.alpha(accent, 0.12)
  onClicked: requested()
}
