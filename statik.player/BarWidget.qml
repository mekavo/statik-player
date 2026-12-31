import QtQuick
import QtQuick.Shapes
import Quickshell.Services.Mpris
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "statik.player"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight
  readonly property var playerWindow: Hyprland.toplevels.values.find(
    win => win.lastIpcObject?.class === "ytm-tui")
  readonly property bool parked: playerWindow?.workspace?.name === "special:statik"
  readonly property bool hasTrack: !!track?.title
  function tint(value, fallback) {
    return typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value) ? value : fallback
  }
  property color highlight: tint(track?.accent, "#ff3349")
  property color detail: tint(track?.detail, "#f3f3f3")
  property color surface: tint(track?.base, "#101010")
  Behavior on highlight { ColorAnimation { duration: Style.duration(180) } }
  Behavior on detail { ColorAnimation { duration: Style.duration(180) } }
  Behavior on surface { ColorAnimation { duration: Style.duration(180) } }
  property bool popupOpen: false
  property var track: null
  property string artwork: ""
  property string backdrop: ""
  property var levels: []
  property bool expanded: false
  readonly property bool live: hasTrack && !track.closed
  readonly property bool starting: attempts > 0 || (!hasTrack && (pending.running || track?.quickStart === "starting"))
  Timer { id: pending; interval: 1500 }
  readonly property bool reconnect: !hasTrack && track?.quickStart === "connect" && !track?.selection
  property string launcher: ""
  readonly property string legacyLauncher: Quickshell.env("HOME") + "/.local/bin/statik-player"
  readonly property url installPage: "https://github.com/mekavo/statik-player/releases/latest"
  Process {
    id: probe
    command: ["sh", "-c",
      'if [ -x /usr/bin/statik-player ]; then printf %s /usr/bin/statik-player; elif [ -x "$1" ]; then printf %s "$1"; fi',
      "statik-probe", root.legacyLauncher]
    stdout: StdioCollector { onStreamFinished: root.launcher = text }
  }
  Component.onCompleted: probe.running = true
  Timer {
    interval: 1000
    running: root.popupOpen && !root.launcher
    repeat: true
    onTriggered: probe.running = true
  }
  onLauncherChanged: {
    connectFeed()
  }
  function expandPlayer() {
    if (!launcher) return
    if (launcher === "/usr/bin/statik-player")
      Util.execArgv(["uwsm-app", "--", "gtk-launch", "--", "statik-player.desktop"])
    else
      Util.execArgv([launcher, "--window"])
    close()
  }
  property var upcoming: []
  readonly property string runtimeDir: Quickshell.env("XDG_RUNTIME_DIR") || ""
  readonly property string runtime: runtimeDir ? runtimeDir + "/ytm-tui/" : ""
  property bool useSavedCard: false
  function close() { popupOpen = false }
  function connectFeed() {
    feed.connected = popupOpen && !!launcher && !!runtime
  }
  function loadSavedCard() {
    if (popupOpen && launcher && runtime && !feed.connected && !attempts) {
      useSavedCard = true
      savedCard.running = true
    }
  }
  function send(action) {
    if (feed.connected) {
      feed.write(action + "\n")
      feed.flush()
    } else if (launcher) {
      Quickshell.execDetached([launcher, action])
    }
  }
  function jpeg(value) {
    return typeof value === "string" && /^[A-Za-z0-9+/=]+$/.test(value)
      ? "data:image/jpeg;base64," + value : ""
  }
  function clearTrack() {
    track = null
    artwork = backdrop = ""
    levels = []
    upcoming = []
  }
  function accept(line, saved) {
    if (!popupOpen || line.length > 100000 || (saved && (!useSavedCard || feed.connected))) return
    try {
      const row = JSON.parse(line)
      if (!saved && Array.isArray(row.levels)) {
        levels = row.levels.slice(0, 12)
        return
      }
      if (typeof row.title !== "string" || typeof row.artist !== "string") return
      if (saved && !row.resume_id) row.resume_id = row.token  // RC3 session snapshot
      if (saved && (!row.closed || !/^(local|youtube)-[0-9a-f]{24}$/.test(row.resume_id))) return
      if (typeof row.art === "string") {
        artwork = jpeg(row.art)
        backdrop = jpeg(row.backdrop)
      }
      const next = row.queue || []
      if (JSON.stringify(next) !== JSON.stringify(upcoming)) upcoming = next
      track = row
    } catch (error) { clearTrack() }
  }
  // Retry only during an explicit cold start. No polling with the card closed.
  property int attempts: 0
  property bool startFailed: false
  Timer {
    interval: 300
    repeat: true
    running: root.popupOpen && root.attempts > 0 && !feed.connected
    onTriggered: {
      root.attempts--
      if (root.attempts)
        root.connectFeed()
      else
        root.startFailed = true
    }
  }
  onPopupOpenChanged: {
    attempts = 0
    startFailed = false
    useSavedCard = false
    savedCard.running = false
    pending.stop()
    probe.running = popupOpen
    if (!popupOpen) clearTrack()
    connectFeed()
    expanded = false
  }
  Process {
    id: savedCard
    command: ["cat", root.runtime + "card.json"]
    stdout: StdioCollector { onStreamFinished: root.accept(text, true) }
  }
  function stamp(value) {
    const seconds = Math.max(0, Math.floor(Number(value) || 0))
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0")
  }

  Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  // Follow STATIK alone, even when another player owns the desktop media keys.
  readonly property var statikPlayer: Mpris.players.values.find(
    player => player.dbusName === "org.mpris.MediaPlayer2.statik")
  property string indicator: !statikPlayer ? "" :
    statikPlayer.playbackState === MprisPlaybackState.Playing ? "playing" :
    statikPlayer.playbackState === MprisPlaybackState.Paused ? "paused" : "stopped"

  // The transport symbol sits on the platter, leaving the tonearm visible.
  component Deck: Rectangle {
    id: deck
    width: 20
    height: 18
    radius: 1.5
    color: "#ffffff"
    property color ink: Commons.Color.background
    Rectangle {
      x: 1.5; width: 13; height: 13; radius: 6.5
      anchors.verticalCenter: parent.verticalCenter
      color: deck.ink
      Rectangle {
        anchors.centerIn: parent
        width: 5; height: 5; radius: 2.5
        color: deck.color
        visible: !root.indicator
      }
      Shape {
        visible: root.indicator === "playing"
        anchors.fill: parent
        ShapePath {
          strokeWidth: -1
          fillColor: deck.color
          startX: 4; startY: 2
          PathLine { x: 11; y: 6.5 }
          PathLine { x: 4; y: 11 }
          PathLine { x: 4; y: 2 }
        }
      }
      Row {
        visible: root.indicator === "paused"
        anchors.centerIn: parent
        spacing: 2
        Rectangle { width: 2.5; height: 8; color: deck.color }
        Rectangle { width: 2.5; height: 8; color: deck.color }
      }
      Rectangle {
        visible: root.indicator === "stopped"
        anchors.centerIn: parent
        width: 7; height: 7; radius: 0.6
        color: deck.color
      }
    }
    Rectangle { x: 15; y: 3; width: 3.5; height: 3.5; radius: 2; color: deck.ink }
    Rectangle {
      x: 16; y: 5; width: 1.6; height: 9
      transformOrigin: Item.Top; rotation: 17; color: deck.ink
    }
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    iconComponent: Deck {}
    tooltipText: {
      const title = root.statikPlayer?.trackTitle || root.track?.title
      const artist = root.statikPlayer?.trackArtist || root.track?.artist
      return title ? (artist ? artist + " — " + title : title) : "STATIK"
    }
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.MiddleButton)
        root.send("next")
      else if (mouseButton === Qt.RightButton)
        root.send("previous")
      else if (mouseButton === Qt.LeftButton)
        root.popupOpen = !root.popupOpen
    }
    onWheelMoved: function(delta) {
      root.send(delta > 0 ? "up" : "down")
    }
  }

  Socket {
    id: feed
    property bool wasConnected: false
    path: root.runtime ? root.runtime + "control" : ""
    onError: root.loadSavedCard()
    onConnectionStateChanged: {
      if (connected) {
        wasConnected = true
        root.useSavedCard = false
        root.startFailed = false
        root.clearTrack()
        if (root.attempts) pending.restart()
        root.attempts = 0
        write("watch")
        flush()
      } else if (wasConnected) {
        wasConnected = false
        root.clearTrack()
        root.loadSavedCard()
      }
    }
    parser: SplitParser { onRead: line => root.accept(line, false) }
  }

  component KeyButton: Button {
    required property string action
    width: Style.space(30)
    height: Style.space(30)
    horizontalPadding: 0
    verticalPadding: 0
    focusable: true
    accent: root.highlight
    foreground: root.detail
    tooltipText: strings.t(action)
    Accessible.name: tooltipText
    onClicked: root.send(action)
  }

  component LabelText: Text {
    textFormat: Text.PlainText
    font.family: "monospace"
    font.pixelSize: Style.font.body
    color: "#f3f3f3"
    elide: Text.ElideRight
    maximumLineCount: 1
  }

  KeyboardPanel {
    id: popup
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.popupOpen
    borderSpec: Border.flat(Qt.alpha(root.highlight, 0.8), Style.space(1))
    contentWidth: popup.fittedContentWidth(Style.space(344))
    contentHeight: popup.fittedContentHeight(popup.loadedContentHeight)
    focusTarget: popup.loadedContent
    content: Loader {
      sourceComponent: root.launcher ? playerContent : installContent
    }
  }

  Component {
    id: installContent
    Column {
      width: parent.width
      spacing: Style.space(8)
      Keys.onEscapePressed: root.close()
      LabelText { text: "STATIK"; font.bold: true }
      LabelText { text: strings.t("installHint"); width: parent.width; wrapMode: Text.WordWrap }
      Button {
        width: parent.width
        height: Style.space(38)
        focusable: true
        text: strings.t("install")
        Accessible.name: text
        onClicked: openInstall.running = true
      }
      Process {
        id: openInstall
        command: ["xdg-open", root.installPage.toString()]
        onExited: function(exitCode) { installError.visible = exitCode !== 0 }
      }
      LabelText {
        id: installError
        visible: false
        width: parent.width
        wrapMode: Text.WordWrap
        text: strings.t("installError")
      }
    }
  }

  Component {
    id: playerContent
    Column {
      id: column
      // KeyboardPanel exposes the border, but its fill lives on the enclosing
      // BorderSurface. Scope this binding to the card, never the shell theme.
      readonly property Item cardSurface: {
        for (let item = parent; item; item = item.parent)
          if (item instanceof BorderSurface) return item
        return null
      }
      Binding {
        target: column.cardSurface
        when: column.cardSurface !== null
        property: "color"
        value: Qt.alpha(root.surface, 0.98)
      }
      Keys.onEscapePressed: root.close()
      width: parent.width
      spacing: Style.space(7)
      // Keep the blurred artwork out of the Column's flow.
      Item {
        width: parent.width
        height: expand.height
        Image {
          x: -Style.space(8); y: x
          width: parent.width - 2 * x
          height: Style.space(132)
          source: root.backdrop
          cache: false
          opacity: 0.22
          fillMode: Image.PreserveAspectCrop
          clip: true
          Rectangle {
            anchors.fill: parent
            gradient: Gradient {
              GradientStop { position: 0; color: "transparent" }
              GradientStop { position: 1; color: root.surface }
            }
          }
        }
        LabelText {
          anchors.verticalCenter: parent.verticalCenter
          text: "STATIK"
          font.bold: true
          font.letterSpacing: Style.space(3)
          color: root.highlight
        }
        Row {
          anchors.centerIn: parent
          spacing: Style.space(2)
          height: Style.space(21)
          Repeater {
            model: 12
            Rectangle {
              required property int index
              width: Style.space(4)
              anchors.bottom: parent.bottom
              readonly property int sample: root.levels.length === 3 ? Math.floor(index / 4) : index
              height: Math.max(Style.space(2), parent.height * (root.levels[sample] || 0) / 8)
              color: index < 8 ? root.highlight : root.detail
              opacity: root.levels.length ? 0.95 : 0.3
              Behavior on height { NumberAnimation { duration: Style.duration(55) } }
            }
          }
        }
        ExpandButton {
          id: expand
          anchors.right: parent.right
          appName: "STATIK Player"
          accent: root.highlight
          minimized: root.parked
          onRequested: root.expandPlayer()
        }
      }
      Row {
        width: parent.width
        spacing: Style.space(12)
        Item {
          id: cover
          width: Style.space(root.hasTrack ? 78 : 116)
          height: Style.space(78)
          Image {
            anchors.fill: parent
            source: root.artwork || Qt.resolvedUrl("turntable.png")
            fillMode: root.artwork ? Image.PreserveAspectCrop : Image.PreserveAspectFit
            smooth: true
            mipmap: !root.artwork
            cache: false
          }
        }
        Column {
          width: parent.width - cover.width - parent.spacing - (heart.visible ? heart.width + parent.spacing : 0)
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(3)
          LabelText {
            width: parent.width
            text: root.hasTrack ? ((root.track.closed ? strings.t("resume") : root.track.loading ? strings.t("loading") : root.track.playing ? "▶" : "Ⅱ") + " · " + strings.t(root.track.source)).toUpperCase() : strings.t("quick")
            color: root.highlight
            font.pixelSize: Style.space(12)
          }
          LabelText { width: parent.width; text: root.track?.title || root.track?.selection || strings.t("idle"); font.bold: true }
          LabelText { width: parent.width; text: root.hasTrack ? root.track.artist : root.starting ? strings.t("starting") : root.reconnect ? strings.t("connect") : root.track?.quickStart === "empty" && !root.track?.selection ? strings.t("empty") : strings.t("choose"); color: root.detail; opacity: 0.85 }
        }
        Button {
          id: heart
          visible: !!root.track?.canLike
          enabled: !root.track?.liking
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(30); height: width
          horizontalPadding: 0
          focusable: true
          iconText: root.track?.liked ? "󰋑" : "󰋕"
          foreground: root.track?.liked ? root.highlight : root.detail
          tooltipText: strings.t(root.track?.liked ? "unlike" : "like")
          Accessible.name: tooltipText
          onClicked: root.send("like:" + root.track.serial + ":0")
        }
      }
      Row {
        visible: root.hasTrack
        width: parent.width
        spacing: Style.space(8)
        LabelText { id: elapsed; text: root.stamp(root.track?.position) }
        Item {
          width: Math.max(0, parent.width - elapsed.width - total.width - 2 * parent.spacing)
          height: elapsed.height
          Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width
            height: Style.space(5)
            color: Qt.alpha(root.detail, 0.2)
            Rectangle {
              height: parent.height
              width: parent.width * (seekArea.pressed ? seekArea.fraction : Math.min(1, (root.track?.position || 0) / (root.track?.duration || 1)))
              color: root.highlight
              Rectangle {
                anchors.horizontalCenter: parent.right; anchors.verticalCenter: parent.verticalCenter
                width: Style.space(9); height: width; radius: width / 2
                color: root.highlight
                visible: root.live
              }
            }
          }
          MouseArea {
            id: seekArea
            anchors.fill: parent
            enabled: root.live && root.track.duration > 0
            cursorShape: Qt.PointingHandCursor
            property int serial
            readonly property real fraction: Math.min(1, Math.max(0, mouseX / Math.max(1, width)))
            onPressed: serial = root.track.serial
            onReleased: root.send("seek:" + serial + ":" + Math.round(fraction * 10000))
          }
        }
        LabelText { id: total; text: root.track?.duration ? root.stamp(root.track.duration) : "–:––" }
      }
      Button {
        visible: !root.hasTrack && !root.reconnect && !root.starting
        height: Style.space(32)
        width: parent.width
        focusable: true
        text: strings.t("open")
        Accessible.name: text
        onClicked: root.expandPlayer()
      }
      Button {
        visible: !root.live
        enabled: !root.starting
        height: Style.space(38)
        width: parent.width
        focusable: true
        text: strings.t(root.starting ? "starting" : root.reconnect ? "open" : root.track?.closed ? "resume" : "play")
        Accessible.name: text
        background: root.highlight
        foreground: hot || activeFocus ? root.detail : root.surface
        onClicked: {
          root.startFailed = false
          if (root.reconnect) {
            root.expandPlayer()
            return
          }
          if (feed.connected) {
            pending.restart()
            root.send("play")
            return
          }
          if (!root.runtime) {
            root.startFailed = true
            return
          }
          root.attempts = 40
          const launcher = root.launcher
          Quickshell.execDetached(root.track?.closed
            ? [launcher, "--card-resume", root.track.resume_id]
            : [launcher, "--card-play"])
        }
      }
      LabelText {
        visible: root.startFailed
        width: parent.width
        wrapMode: Text.WordWrap
        maximumLineCount: 2
        text: strings.t("startFailed")
      }
      Row {
        width: parent.width
        spacing: Style.space(4)
        visible: root.live
        Repeater {
          model: ["shuffle", "previous", "toggle", "next", "repeat"]
          KeyButton {
            required property string modelData
            action: modelData
            width: (column.width - 4 * Style.space(4)) / 5
            height: Style.space(36)
            enabled: action !== "shuffle" || !!root.track?.shuffled || !!root.track?.canShuffle
            readonly property bool lit: action === "toggle" || (action === "shuffle" && !!root.track?.shuffled) || (action === "repeat" && !!root.track?.repeat)
            background: Qt.alpha(root.highlight, lit ? 0.2 : 0.06)
            foreground: lit ? root.highlight : "#f3f3f3"
            iconText: action === "toggle" ? (root.track?.playing || root.track?.loading ? "󰏤" : "󰐊") :
                      action === "previous" ? "󰒮" : action === "next" ? "󰒭" :
                      action === "shuffle" ? "󰒟" : ["󰑗", "󰑖", "󰑘"][root.track?.repeat || 0]
            tooltipText: strings.t(action === "repeat" ? ["off","all","one"][root.track?.repeat || 0] :
                          action === "shuffle" && root.track?.shuffled ? "undo" : action)
          }
        }
      }
      Row {
        visible: root.live
        width: parent.width
        spacing: Style.space(4)
        KeyButton {
          id: mute
          action: "mute"
          iconText: root.track?.muted ? "󰖁" : "󰕾"
          tooltipText: strings.t(root.track?.muted ? "unmute" : "mute")
        }
        KeyButton { action: "down"; text: "−" }
        Item {
          height: mute.height
          width: Math.max(0, parent.width - mute.width * 3 - percent.width - parent.spacing * 4)
          Row {
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(2)
            Repeater {
              model: 20
              Rectangle {
                required property int index
                width: Math.max(1, (parent.parent.width - 19 * parent.spacing) / 20)
                height: Style.space(8)
                color: root.highlight
                opacity: !root.track?.muted && index * 5 < root.track?.volume ? 1 : 0.2
              }
            }
          }
          MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: mouse => {
              const fraction = Math.max(0, Math.min(1, mouse.x / Math.max(1, width)))
              root.send("volume:" + Math.round(fraction * 100))
            }
            onWheel: wheel => root.send(wheel.angleDelta.y > 0 ? "up" : "down")
          }
        }
        LabelText {
          id: percent
          anchors.verticalCenter: parent.verticalCenter
          text: (root.track?.appVolume ? strings.t("app") + " " : "") + (root.track?.volume || 0) + "%"
        }
        KeyButton { action: "up"; text: "+" }
      }
      Rectangle { visible: root.live; width: parent.width; height: 1; color: Qt.alpha(root.detail, 0.2) }
      Button {
        visible: root.live
        width: parent.width
        height: Style.space(25)
        horizontalPadding: 0
        verticalPadding: 0
        enabled: root.upcoming.length > 0
        focusable: true
        Accessible.name: strings.t("queue")
        onClicked: root.expanded = !root.expanded
        LabelText {
          anchors.verticalCenter: parent.verticalCenter
          text: (root.upcoming.length ? strings.t("queue") : strings.t("end")).toUpperCase()
          color: root.highlight; font.bold: true; font.pixelSize: Style.space(12)
        }
        LabelText {
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          text: !root.upcoming.length ? "" : root.expanded ? "▴" : "▾"
          color: root.detail
        }
      }
      Repeater {
        model: root.expanded ? root.upcoming : root.upcoming.slice(0, 1)
        Button {
          required property var modelData
          width: column.width
          height: Style.space(26)
          horizontalPadding: 0
          verticalPadding: 0
          focusable: true
          Accessible.name: modelData.title
          onClicked: root.send(modelData.command)
          LabelText {
            width: Math.max(0, parent.width - lengthText.width - Style.space(10))
            anchors.verticalCenter: parent.verticalCenter
            text: modelData.title
          }
          LabelText {
            id: lengthText
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: modelData.duration
            color: root.detail
          }
        }
      }
    }
  }
}
