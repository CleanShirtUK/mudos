import QtQuick
import QtMultimedia

Video {
    muted: true
    loops: MediaPlayer.Infinite
    autoPlay: true
    fillMode: VideoOutput.PreserveAspectFit
}
