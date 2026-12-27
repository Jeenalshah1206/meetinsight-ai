
const OFFSCREEN_DOCUMENT = "offscreen.html";

let creatingOffscreenDocument = null;

async function setupOffscreenDocument() {
    const contexts = await chrome.runtime.getContexts({
        contextTypes: ["OFFSCREEN_DOCUMENT"],
        documentUrls: [
            chrome.runtime.getURL(OFFSCREEN_DOCUMENT)
        ]
    });

    if (contexts.length > 0) return;

    if (!creatingOffscreenDocument) {
        creatingOffscreenDocument = chrome.offscreen.createDocument({
            url: OFFSCREEN_DOCUMENT,
            reasons: ["USER_MEDIA"],
            justification:
                "Capture audio from a user-authorized Google Meet tab."
        });
    }

    try {
        await creatingOffscreenDocument;
    } finally {
        creatingOffscreenDocument = null;
    }
}

async function isMeetingActive(tabId) {
    const tab = await chrome.tabs.get(tabId);

    if (!tab.url?.startsWith("https://meet.google.com/")) {
        return false;
    }

    const result = await chrome.scripting.executeScript({
        target: { tabId },
        func: () => {
            const elements = Array.from(
                document.querySelectorAll(
                    'button, [role="button"]'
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
    });

    return result[0]?.result === true;
}

chrome.runtime.onMessage.addListener(
    (request, sender, sendResponse) => {

        if (request.type === "START_CAPTURE_REQUEST") {
            (async () => {
                try {
                    const active = await isMeetingActive(request.tabId);

                    if (!active) {
                        throw new Error(
                            "Meeting not detected. Please join Google Meet."
                        );
                    }

                    await setupOffscreenDocument();

                    const response = await chrome.runtime.sendMessage({
                        type: "START_CAPTURE",
                        streamId: request.streamId
                    });

                    sendResponse(response || {
                        success: false,
                        message: "Audio recorder did not respond."
                    });

                } catch (error) {
                    sendResponse({
                        success: false,
                        message: error.message
                    });
                }
            })();

            return true;
        }

        if (request.type === "STOP_CAPTURE_REQUEST") {
            chrome.runtime.sendMessage({
                type: "STOP_CAPTURE"
            }).then(response => {
                sendResponse(response || {
                    success: false,
                    message: "Audio recorder did not respond."
                });
            }).catch(error => {
                sendResponse({
                    success: false,
                    message: error.message
                });
            });

            return true;
        }
    }
);
