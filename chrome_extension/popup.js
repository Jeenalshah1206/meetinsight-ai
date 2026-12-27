
const meetingStatus = document.getElementById("meetingStatus");
const meetingDetails = document.getElementById("meetingDetails");
const consentCheck = document.getElementById("consentCheck");
const startBtn = document.getElementById("startBtn");
const stopBtn = document.getElementById("stopBtn");
const message = document.getElementById("message");

let meetingDetected = false;
let activeTabId = null;
let recording = false;

// Display meeting status
function showMeetingStatus(detected, title, details) {
    meetingDetected = detected;

    meetingStatus.textContent = title;
    meetingDetails.textContent = details;

    meetingStatus.className = detected
        ? "status success"
        : "status error";

    updateStartButton();
}

// Enable or disable Start button
function updateStartButton() {
    startBtn.disabled =
        !meetingDetected ||
        !consentCheck.checked ||
        recording;
}

// Check whether Google Meet is active
async function checkMeeting() {
    meetingDetected = false;
    activeTabId = null;

    meetingStatus.textContent = "Checking meeting...";
    meetingDetails.textContent = "Please wait...";
    startBtn.disabled = true;

    try {
        const tabs = await Promise.race([
            chrome.tabs.query({
                active: true,
                currentWindow: true
            }),
            new Promise((_, reject) =>
                setTimeout(
                    () => reject(new Error("Tab detection timed out.")),
                    4000
                )
            )
        ]);

        const tab = tabs[0];

        if (!tab || !tab.id || !tab.url) {
            showMeetingStatus(
                false,
                "Meeting not detected",
                "No active browser tab found."
            );
            return;
        }

        activeTabId = tab.id;

        if (!tab.url.startsWith("https://meet.google.com/")) {
            showMeetingStatus(
                false,
                "Meeting not detected",
                "Please open Google Meet and join a meeting."
            );
            return;
        }

        const result = await Promise.race([
            chrome.scripting.executeScript({
                target: { tabId: tab.id },
                func: () => {
                    const elements = Array.from(
                        document.querySelectorAll(
                            'button, [role="button"], [aria-label], [data-tooltip]'
                        )
                    );

                    return elements.some(element => {
                        const label = (
                            (element.getAttribute("aria-label") || "") +
                            " " +
                            (element.getAttribute("data-tooltip") || "") +
                            " " +
                            (element.innerText || "")
                        ).toLowerCase();

                        return /leave call|leave meeting|hang up/.test(label);
                    });
                }
            }),
            new Promise((_, reject) =>
                setTimeout(
                    () => reject(new Error("Meeting detection timed out.")),
                    5000
                )
            )
        ]);

        const detected = result?.[0]?.result === true;

        if (detected) {
            showMeetingStatus(
                true,
                "Meeting detected",
                "An active Google Meet call appears to be running."
            );
        } else {
            showMeetingStatus(
                false,
                "Meeting not detected",
                "Google Meet is open, but an active call was not confirmed."
            );
        }

    } catch (error) {
        console.error("Meeting detection error:", error);

        showMeetingStatus(
            false,
            "Detection failed",
            error.message
        );
    }
}

// Consent checkbox
consentCheck.addEventListener("change", updateStartButton);

// Start recording
startBtn.addEventListener("click", async () => {
    if (!meetingDetected || !consentCheck.checked || !activeTabId) {
        return;
    }

    try {
        startBtn.disabled = true;
        message.textContent = "Starting recording...";

        const streamId = await chrome.tabCapture.getMediaStreamId({
            targetTabId: activeTabId
        });

        const response = await chrome.runtime.sendMessage({
            type: "START_CAPTURE_REQUEST",
            streamId: streamId,
            tabId: activeTabId
        });

        if (!response || !response.success) {
            throw new Error(
                response?.message || "Recording could not start."
            );
        }

        recording = true;

        message.textContent = "Recording started successfully!";
        stopBtn.disabled = false;

        updateStartButton();

    } catch (error) {
        console.error("Start recording error:", error);

        message.textContent = error.message;
        updateStartButton();
    }
});

// Stop recording
stopBtn.addEventListener("click", async () => {
    try {
        stopBtn.disabled = true;
        message.textContent = "Stopping recording...";

        const response = await chrome.runtime.sendMessage({
            type: "STOP_CAPTURE_REQUEST"
        });

        if (!response || !response.success) {
            throw new Error(
                response?.message || "Unable to stop recording."
            );
        }

        recording = false;

        message.textContent = "Recording stopped successfully!";
        updateStartButton();

    } catch (error) {
        console.error("Stop recording error:", error);

        message.textContent = error.message;
        stopBtn.disabled = false;
    }
});

// Initial detection
checkMeeting();
