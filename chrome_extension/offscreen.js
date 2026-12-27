
let mediaStream = null;
let mediaRecorder = null;
let audioContext = null;
let audioSource = null;

// Start capturing Google Meet tab audio
async function startCapture(streamId) {
    if (mediaRecorder && mediaRecorder.state === "recording") {
        console.log("Audio capture is already running.");
        return;
    }

    try {
        mediaStream = await navigator.mediaDevices.getUserMedia({
            audio: {
                mandatory: {
                    chromeMediaSource: "tab",
                    chromeMediaSourceId: streamId
                }
            },
            video: false
        });

        console.log("Google Meet audio stream received!");

        audioContext = new AudioContext();

        audioSource = audioContext.createMediaStreamSource(mediaStream);
        audioSource.connect(audioContext.destination);

        const mimeType = MediaRecorder.isTypeSupported(
            "audio/webm;codecs=opus"
        )
            ? "audio/webm;codecs=opus"
            : "audio/webm";

        mediaRecorder = new MediaRecorder(mediaStream, {
            mimeType: mimeType
        });

        mediaRecorder.ondataavailable = (event) => {
            if (event.data && event.data.size > 0) {
                console.log(
                    "Audio chunk received:",
                    event.data.size,
                    "bytes"
                );
            }
        };

        mediaRecorder.onstart = () => {
            console.log("MeetInsight AI audio recording started.");
        };

        mediaRecorder.onerror = (event) => {
            console.error("Recording error:", event.error);
        };

        mediaRecorder.start(1000);

    } catch (error) {
        console.error("Audio capture failed:", error);
        throw error;
    }
}

// Stop audio capture
async function stopCapture() {
    if (mediaRecorder && mediaRecorder.state !== "inactive") {
        mediaRecorder.stop();
    }

    if (mediaStream) {
        mediaStream.getTracks().forEach(track => track.stop());
        mediaStream = null;
    }

    if (audioSource) {
        audioSource.disconnect();
        audioSource = null;
    }

    if (audioContext) {
        await audioContext.close();
        audioContext = null;
    }

    mediaRecorder = null;

    console.log("MeetInsight AI audio capture stopped.");
}

// Receive commands from background.js
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {

    if (message.type === "START_CAPTURE") {
        startCapture(message.streamId)
            .then(() => {
                sendResponse({
                    success: true,
                    message: "Audio capture started."
                });
            })
            .catch((error) => {
                sendResponse({
                    success: false,
                    message: error.message
                });
            });

        return true;
    }

    if (message.type === "STOP_CAPTURE") {
        stopCapture().then(() => {
            sendResponse({
                success: true,
                message: "Audio capture stopped."
            });
        });

        return true;
    }
});
