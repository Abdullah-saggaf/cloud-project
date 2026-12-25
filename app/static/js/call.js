/* The video room.
 *
 * Both browsers send short messages through the server until they can talk to
 * each other directly. The provider's browser always makes the connection offer,
 * so the two sides never both offer at once.
 *
 * hello      "I just joined"               ready  "I was already here" (patient only)
 * offer/answer  how each side sends video  candidate  an address to try
 * bye        "I left"
 */
(() => {
  const room = document.querySelector("[data-call]");
  if (!room) return;

  const POLL_MS = 1000;
  const isProvider = room.dataset.role === "provider";
  const signalsUrl = room.dataset.signalsUrl;
  const iceServers = JSON.parse(room.dataset.iceServers);
  const csrfToken = document.querySelector("[data-csrf]").dataset.csrf;
  const me = crypto.randomUUID();

  const find = (name) => room.querySelector(`[data-${name}]`);
  const remoteVideo = find("remote-video");
  const selfVideo = find("self-video");
  const status = find("status");
  const buttons = { join: find("join"), mic: find("mic"), camera: find("camera"), screen: find("screen"), leave: find("leave") };

  let localStream = null;
  let screenTrack = null;
  let connection = null;
  let other = null; // the id of the browser at the other end
  let waitingCandidates = [];
  let after = 0;
  let joined = false;
  let visit = 0; // goes up with each join, so polling from an earlier one stops
  let sendQueue = Promise.resolve();

  function say(text, state) {
    status.textContent = text;
    room.dataset.state = state;
  }

  // --- Messages through the server ---

  function post(data, options = {}) {
    return fetch(signalsUrl, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrfToken },
      body: JSON.stringify({ sender: me, data }),
      ...options,
    });
  }

  // One at a time, so messages arrive in the order they were sent.
  function send(data) {
    sendQueue = sendQueue.then(() => post(data)).catch(() => {});
    return sendQueue;
  }

  async function poll() {
    const mine = ++visit;
    while (joined && mine === visit) {
      try {
        const response = await fetch(`${signalsUrl}?after=${after}`);
        if (mine !== visit) return;
        if (response.status === 409) return ended();
        if (response.redirected || !response.ok) throw new Error("not available");
        for (const message of await response.json()) {
          after = message.id;
          await receive(message.sender, message.data).catch((error) => console.warn("Call:", error.name));
        }
      } catch {
        if (joined && room.dataset.state !== "connected") say("Can’t reach MediConnect. Trying again.", "problem");
      }
      await new Promise((done) => setTimeout(done, POLL_MS));
    }
  }

  async function receive(sender, data) {
    if (data.to && data.to !== me) return; // meant for an earlier visit to this room

    if (data.type === "hello" || data.type === "ready") {
      if (isProvider) {
        const working = connection && !["failed", "closed"].includes(connection.connectionState);
        if (sender === other && working) return;
        await offerTo(sender);
      } else if (data.type === "hello") {
        send({ type: "ready", to: sender });
      }
    } else if (data.type === "offer") {
      startConnection(sender);
      await connection.setRemoteDescription(data.description);
      await fillPlaces();
      await connection.setLocalDescription();
      send({ type: "answer", to: sender, description: connection.localDescription });
      await useWaitingCandidates();
    } else if (sender !== other || !connection) {
      return;
    } else if (data.type === "answer") {
      await connection.setRemoteDescription(data.description);
      await useWaitingCandidates();
    } else if (data.type === "candidate") {
      if (connection.remoteDescription) await connection.addIceCandidate(data.candidate);
      else waitingCandidates.push(data.candidate);
    } else if (data.type === "bye") {
      stopConnection();
      say(`${room.dataset.other} left. You can wait here in case they come back.`, "waiting");
    }
  }

  // --- The connection between the two browsers ---

  function startConnection(sender) {
    stopConnection();
    other = sender;
    const current = new RTCPeerConnection({ iceServers });
    connection = current;
    say(`Connecting to ${room.dataset.other}`, "connecting");

    // Fixed places for sound and picture, so a call also works without a camera.
    const [audio] = localStream.getAudioTracks();
    const video = screenTrack || localStream.getVideoTracks()[0];
    if (isProvider) {
      for (const [kind, track] of [["audio", audio], ["video", video]]) {
        current.addTransceiver(track || kind, { direction: "sendrecv", streams: [localStream] });
      }
    }
    current.ontrack = ({ track }) => {
      const stream = remoteVideo.srcObject || new MediaStream();
      stream.addTrack(track);
      remoteVideo.srcObject = stream;
    };
    current.onicecandidate = ({ candidate }) => {
      if (candidate) send({ type: "candidate", to: sender, candidate });
    };
    current.onconnectionstatechange = () => {
      if (current !== connection) return;
      if (current.connectionState === "connected") {
        say(`Connected to ${room.dataset.other}`, "connected");
      } else if (current.connectionState === "disconnected") {
        say("The connection is weak. Trying to recover.", "problem");
      } else if (current.connectionState === "failed") {
        say("The connection dropped. Trying again.", "problem");
        if (isProvider) offerTo(sender);
      }
    };
  }

  async function offerTo(sender) {
    startConnection(sender);
    await connection.setLocalDescription();
    send({ type: "offer", to: sender, description: connection.localDescription });
  }

  // The patient's side fills the places that the provider's offer created.
  async function fillPlaces() {
    const [audio] = localStream.getAudioTracks();
    const video = screenTrack || localStream.getVideoTracks()[0];
    for (const transceiver of connection.getTransceivers()) {
      const track = transceiver.receiver.track.kind === "audio" ? audio : video;
      transceiver.direction = "sendrecv";
      if (track) await transceiver.sender.replaceTrack(track);
    }
  }

  async function useWaitingCandidates() {
    const candidates = waitingCandidates;
    waitingCandidates = [];
    for (const candidate of candidates) await connection.addIceCandidate(candidate);
  }

  function stopConnection() {
    if (connection) connection.close();
    connection = null;
    other = null;
    waitingCandidates = [];
    remoteVideo.srcObject = null;
  }

  // --- Camera, microphone and buttons ---

  async function openDevices() {
    if (!navigator.mediaDevices) throw new Error("insecure");
    try {
      return await navigator.mediaDevices.getUserMedia({ audio: true, video: { width: { ideal: 1280 } } });
    } catch (error) {
      if (error.name === "NotAllowedError") throw error;
      return navigator.mediaDevices.getUserMedia({ audio: true }); // no camera, or it is in use
    }
  }

  async function join() {
    buttons.join.disabled = true;
    say("Allow your camera and microphone if the browser asks.", "starting");
    try {
      localStream = await openDevices();
    } catch (error) {
      buttons.join.disabled = false;
      const blocked = error.name === "NotAllowedError";
      say(
        blocked
          ? "Your browser blocked the camera and microphone. Allow them for this site, then join again."
          : "No microphone was found. Connect one, then join again.",
        "problem",
      );
      return;
    }
    selfVideo.srcObject = localStream;
    buttons.join.hidden = true;
    for (const name of ["mic", "camera", "leave"]) buttons[name].hidden = false;
    buttons.screen.hidden = !navigator.mediaDevices.getDisplayMedia;
    buttons.camera.disabled = localStream.getVideoTracks().length === 0;

    try {
      const response = await post({ type: "hello" });
      if (response.status === 409) return ended();
      if (!response.ok) throw new Error("not available");
      after = (await response.json()).after;
    } catch {
      leave(false);
      say("Can’t reach MediConnect. Check your internet connection and join again.", "problem");
      return;
    }
    joined = true;
    say(`Waiting for ${room.dataset.other} to join`, "waiting");
    buttons.mic.focus(); // the Join button, which had the focus, is hidden now
    poll();
  }

  function leave(tellOther = true) {
    // keepalive lets this message go out even if the page is closing.
    if (joined && tellOther) post({ type: "bye" }, { keepalive: true }).catch(() => {});
    joined = false;
    stopConnection();
    stopSharing();
    if (localStream) localStream.getTracks().forEach((track) => track.stop());
    localStream = null;
    selfVideo.srcObject = null;
    for (const name of ["mic", "camera", "screen", "leave"]) buttons[name].hidden = true;
    for (const name of ["mic", "camera"]) showSwitch(buttons[name], true);
    buttons.join.hidden = false;
    buttons.join.disabled = false;
    say("You left the call.", "idle");
  }

  function ended() {
    leave(false);
    buttons.join.hidden = true;
    say("This consultation has ended.", "ended");
  }

  function showSwitch(button, on) {
    button.dataset.off = String(!on); // picks the icon. The label already tells screen readers.
    button.querySelector("span").textContent = on ? button.dataset.onLabel : button.dataset.offLabel;
  }

  function toggle(button, tracks) {
    const on = !tracks[0].enabled;
    tracks.forEach((track) => { track.enabled = on; });
    showSwitch(button, on);
  }

  function videoSender() {
    const place = connection && connection.getTransceivers().find((t) => t.receiver.track.kind === "video");
    return place && place.sender;
  }

  function stopSharing() {
    if (!screenTrack) return;
    screenTrack.stop();
    screenTrack = null;
    const sender = videoSender();
    if (sender) sender.replaceTrack(localStream.getVideoTracks()[0] || null);
    selfVideo.srcObject = localStream;
    showSwitch(buttons.screen, true);
  }

  async function shareScreen() {
    if (screenTrack) return stopSharing();
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({ video: true });
      [screenTrack] = stream.getVideoTracks();
      screenTrack.onended = stopSharing;
      selfVideo.srcObject = stream;
      showSwitch(buttons.screen, false);
      const sender = videoSender();
      if (sender) await sender.replaceTrack(screenTrack);
    } catch {
      // The person closed the browser's screen picker.
    }
  }

  buttons.join.addEventListener("click", join);
  buttons.leave.addEventListener("click", () => {
    leave();
    buttons.join.focus();
  });
  buttons.mic.addEventListener("click", () => toggle(buttons.mic, localStream.getAudioTracks()));
  buttons.camera.addEventListener("click", () => toggle(buttons.camera, localStream.getVideoTracks()));
  buttons.screen.addEventListener("click", shareScreen);
  window.addEventListener("pagehide", () => joined && leave());

  // --- The provider's note, saved without leaving the call ---

  const noteForm = document.querySelector("[data-call-note]");
  if (noteForm) {
    const result = noteForm.querySelector("[data-note-status]");
    noteForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      result.textContent = "Saving";
      try {
        const response = await fetch(noteForm.action, { method: "POST", body: new FormData(noteForm) });
        const signedOut = response.redirected && response.url.includes("/auth/");
        const saved = response.ok && !signedOut;
        result.textContent = saved ? "Note saved." : "The note was not saved. Check it and try again.";
        if (saved) noteForm.dispatchEvent(new Event("saved", { bubbles: true }));
      } catch {
        result.textContent = "The note was not saved. Check your internet connection and try again.";
      }
    });
  }
})();
