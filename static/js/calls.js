/* =========================================================
   FRAMEUP — WEBRTC CALL ENGINE
   ========================================================= */

console.log("FrameUp WebRTC engine loaded");

let frameupPeerConnection = null;
let frameupLocalStream = null;
let frameupRemoteStream = null;

Object.defineProperty(window, "frameupPeerConnection", {
    get: function () {
        return frameupPeerConnection;
    }
});

/*
 * Expose the active media streams to the
 * dedicated FrameUp Call page.
 */
Object.defineProperty(window, "frameupLocalStream", {
    get: function () {
        return frameupLocalStream;
    }
});

Object.defineProperty(window, "frameupRemoteStream", {
    get: function () {
        return frameupRemoteStream;
    }
});

function createFrameUpPeerConnection() {
    frameupPeerConnection = new RTCPeerConnection({
        iceServers: [
            { urls: "stun:stun.l.google.com:19302" }
        ]
    });

    frameupPeerConnection.onicecandidate = async function (event) {

        if (!event.candidate) {
            return;
        }

        if (!window.activeCallId) {
            console.warn(
                "FrameUp: no active call for ICE candidate"
            );
            return;
        }

        try {

            const response = await fetch(
                `/api/calls/${window.activeCallId}/candidates`,
                {
                    method: "POST",
                    headers: {
                        "Content-Type":
                            "application/json"
                    },
                    body: JSON.stringify({
                        candidate:
                            event.candidate.toJSON()
                    })
                }
            );

            if (!response.ok) {
                console.error(
                    "FrameUp ICE candidate upload failed:",
                    response.status
                );
            }

        } catch (error) {

            console.error(
                "FrameUp ICE candidate error:",
                error
            );

        }
    };

    frameupPeerConnection.ontrack = function (event) {
    console.log("FrameUp remote media received");

    if (!frameupRemoteStream) {
        frameupRemoteStream = new MediaStream();
    }

    frameupRemoteStream.addTrack(event.track);

    const remoteVideo =
        document.getElementById("callRemoteVideo") ||
        document.getElementById("remoteVideo");

    const remoteAudio =
        document.getElementById("callRemoteAudio");

    if (remoteVideo) {
        remoteVideo.srcObject = frameupRemoteStream;
    }

    if (remoteAudio) {
        remoteAudio.srcObject = frameupRemoteStream;

        remoteAudio.play().catch(error => {
            console.warn(
                "FrameUp remote audio autoplay blocked:",
                error
            );
        });
    }
};

    frameupPeerConnection.onconnectionstatechange =
        function () {
            console.log(
                "FrameUp WebRTC state:",
                frameupPeerConnection.connectionState
            );
        };

    return frameupPeerConnection;
}

async function frameupGetLocalMedia(callType) {

    const constraints =
        callType === "video"
            ? {
                audio: true,
                video: true
            }
            : {
                audio: true,
                video: false
            };

    frameupLocalStream =
        await navigator.mediaDevices.getUserMedia(
            constraints
        );

    const localVideo =
        document.getElementById("callLocalVideo") || document.getElementById("localVideo");

    if (localVideo && callType === "video") {
        localVideo.srcObject =
            frameupLocalStream;
    }

    if (frameupPeerConnection) {
        frameupLocalStream
            .getTracks()
            .forEach(function (track) {
                frameupPeerConnection.addTrack(
                    track,
                    frameupLocalStream
                );
            });
    }

    return frameupLocalStream;
}

/* =========================================================
   FRAMEUP — RECEIVER / ANSWER SIDE
   ========================================================= */

async function acceptFrameUpCall(call) {

    try {

        if (!call || !call.id) {
            throw new Error("Invalid incoming call");
        }

        window.activeCallId = call.id;

        console.log(
            "FrameUp accepting call:",
            call.id
        );

        if (typeof openCallWindow === "function") {
            openCallWindow(
                call.call_type === "video"
                    ? "Connecting video call..."
                    : "Connecting voice call..."
            );
        }

        const receiverEndButton =
            document.getElementById("endCallButton");

        if (receiverEndButton) {
            receiverEndButton.hidden = false;
        }

        /*
         * Create the WebRTC connection.
         */
        createFrameUpPeerConnection();

        /*
         * Get microphone/camera.
         */
        await frameupGetLocalMedia(
            call.call_type
        );

        console.log(
            "FrameUp receiver local media ready:",
            call.call_type
        );

        /*
         * Wait for the caller's offer.
         *
         * The dedicated call tab can open before the
         * caller has finished creating the offer, so
         * keep polling instead of failing immediately.
         */
        let callerOffer = null;

        for (let attempt = 0; attempt < 30; attempt++) {

            const signalResponse = await fetch(
                `/api/calls/${call.id}/signal`,
                {
                    cache: "no-store"
                }
            );

            if (signalResponse.ok) {

                const signal =
                    await signalResponse.json();

                if (signal.offer) {
                    callerOffer = signal.offer;
                    break;
                }

            }

            await new Promise(
                resolve => setTimeout(resolve, 1000)
            );
        }

        if (!callerOffer) {
            throw new Error(
                "Caller offer was not received"
            );
        }

        console.log(
            "FrameUp caller offer received"
        );

        /*
         * Set caller's offer.
         */
        await frameupPeerConnection.setRemoteDescription(
            {
                type: "offer",
                sdp: callerOffer
            }
        );

        console.log(
            "FrameUp caller offer accepted"
        );

        /*
         * Create receiver answer.
         */
        const answer =
            await frameupPeerConnection.createAnswer();

        await frameupPeerConnection.setLocalDescription(
            answer
        );

        console.log(
            "FrameUp answer created"
        );

        /*
         * Send answer back to caller.
         */
        const answerResponse = await fetch(
            `/api/calls/${call.id}/signal`,
            {
                method: "POST",
                headers: {
                    "Content-Type":
                        "application/json"
                },
                body: JSON.stringify({
                    type: "answer",
                    data: answer.sdp
                })
            }
        );

        if (!answerResponse.ok) {
            throw new Error(
                "Could not send call answer"
            );
        }

        console.log(
            "FrameUp answer sent"
        );

        /*
         * Start looking for the caller's ICE candidates.
         */
        startFrameUpCandidatePolling(call.id);

    } catch (error) {

        console.error(
            "FrameUp receiver error:",
            error
        );

    }
}


/* Poll for ICE candidates from the other user. */
let frameupCandidateTimer = null;
let frameupKnownCandidates = new Set();

function startFrameUpCandidatePolling(callId) {

    if (frameupCandidateTimer) {
        clearInterval(frameupCandidateTimer);
    }

    frameupKnownCandidates.clear();

    frameupCandidateTimer = setInterval(
        async function () {

            try {

                const response = await fetch(
                    `/api/calls/${callId}/candidates`,
                    {
                        cache: "no-store"
                    }
                );

                if (!response.ok) {
                    return;
                }

                const candidates =
                    await response.json();

                for (const item of candidates) {

                    if (
                        !item.candidate ||
                        frameupKnownCandidates.has(item.id)
                    ) {
                        continue;
                    }

                    frameupKnownCandidates.add(
                        item.id
                    );

                    await frameupPeerConnection
                        .addIceCandidate(
                            item.candidate
                        );

                    console.log(
                        "FrameUp ICE candidate added:",
                        item.id
                    );
                }

            } catch (error) {

                console.error(
                    "FrameUp ICE polling error:",
                    error
                );

            }

        },
        1000
    );
}

/* =========================================================
   FRAMEUP — ACCEPTED CALL EVENT
   ========================================================= */

window.addEventListener(
    "frameupCallAccepted",
    function (event) {

        console.log(
            "FrameUp accepted call event received:",
            event.detail
        );

        acceptFrameUpCall(event.detail);
    }
);


/* =========================================================
   FRAMEUP — CALLER ANSWER POLLING
   ========================================================= */

let frameupAnswerTimer = null;

function startFrameUpAnswerPolling(callId) {

    if (frameupAnswerTimer) {
        clearInterval(frameupAnswerTimer);
    }

    frameupAnswerTimer = setInterval(
        async function () {

            try {

                const response = await fetch(
                    `/api/calls/${callId}/signal`,
                    {
                        cache: "no-store"
                    }
                );

                if (!response.ok) {
                    return;
                }

                const signal =
                    await response.json();

                if (!signal.answer) {
                    return;
                }

                if (
                    !frameupPeerConnection ||
                    frameupPeerConnection
                        .currentRemoteDescription
                ) {
                    return;
                }

                await frameupPeerConnection
                    .setRemoteDescription({
                        type: "answer",
                        sdp: signal.answer
                    });

                console.log(
                    "FrameUp caller received answer"
                );

                clearInterval(frameupAnswerTimer);
                frameupAnswerTimer = null;

                startFrameUpCandidatePolling(callId);

            } catch (error) {

                console.error(
                    "FrameUp answer polling error:",
                    error
                );

            }

        },
        1000
    );
}


/* =========================================================
   FRAMEUP — CALLER ICE CANDIDATE POLLING
   ========================================================= */

let frameupCallerCandidateTimer = null;
let frameupCallerKnownCandidates = new Set();

function startFrameUpCallerCandidatePolling(callId) {

    if (frameupCallerCandidateTimer) {
        clearInterval(frameupCallerCandidateTimer);
    }

    frameupCallerKnownCandidates.clear();

    frameupCallerCandidateTimer = setInterval(
        async function () {

            try {

                if (!frameupPeerConnection) {
                    return;
                }

                const response = await fetch(
                    `/api/calls/${callId}/candidates`,
                    {
                        cache: "no-store"
                    }
                );

                if (!response.ok) {
                    return;
                }

                const candidates =
                    await response.json();

                for (const item of candidates) {

                    if (
                        !item.candidate ||
                        frameupCallerKnownCandidates.has(item.id)
                    ) {
                        continue;
                    }

                    frameupCallerKnownCandidates.add(
                        item.id
                    );

                    await frameupPeerConnection.addIceCandidate(
                        item.candidate
                    );

                    console.log(
                        "FrameUp caller ICE candidate added:",
                        item.id
                    );
                }

            } catch (error) {

                console.error(
                    "FrameUp caller ICE polling error:",
                    error
                );

            }

        },
        1000
    );
}

