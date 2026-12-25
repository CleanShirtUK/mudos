import QtQuick
import QtMultimedia

// A game's clip, always silent. Without an audio output Qt never asks for the
// sound server, which could hold the whole interface up (SoundPlayer).
VideoOutput {
    id: video
    property alias source: player.source
    signal errorOccurred(int error, string errorString)
    fillMode: VideoOutput.PreserveAspectFit
    MediaPlayer {
        id: player
        videoOutput: video
        loops: MediaPlayer.Infinite
        onSourceChanged: if (source.toString() !== "") play()
        onErrorOccurred: (error, errorString) => video.errorOccurred(error, errorString)
    }
}
