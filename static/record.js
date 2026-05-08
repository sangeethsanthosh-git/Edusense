let liveRecorder = null;
let liveStream = null;
let transcriptPoller = null;
let firstChunk = true;

const startLiveBtn = document.getElementById("startLiveBtn");
const stopLiveBtn = document.getElementById("stopLiveBtn");
const liveStatus = document.getElementById("liveStatus");
const liveTranscriptBox = document.getElementById("liveTranscriptBox");
const liveLanguageSelect = document.getElementById("liveLanguageSelect");
const liveModelSelect = document.getElementById("liveModelSelect");

function updateLiveStatus(message) {
  if (liveStatus) {
    liveStatus.textContent = message;
  }
}

function updateTranscriptBox(text) {
  if (liveTranscriptBox) {
    liveTranscriptBox.textContent = text || "Transcript will appear here...";
  }
}

function startTranscriptPolling() {
  stopTranscriptPolling();

  // Polling keeps the UI in sync even if a chunk response arrives late.
  transcriptPoller = window.setInterval(async () => {
    try {
      const response = await fetch("/live_transcript");
      const payload = await response.json();

      if (payload.status === "success") {
        updateTranscriptBox(payload.transcript);
      }
    } catch (error) {
      console.error(error);
    }
  }, 2500);
}

function stopTranscriptPolling() {
  if (transcriptPoller) {
    window.clearInterval(transcriptPoller);
    transcriptPoller = null;
  }
}

async function uploadChunk(blob) {
  const formData = new FormData();
  formData.append("audio", blob, `chunk_${Date.now()}.webm`);
  formData.append("lang", liveLanguageSelect?.value || "auto");
  formData.append("voice_model", liveModelSelect?.value || "auto");
  if (firstChunk) {
    formData.append("reset", "1");
    firstChunk = false;
  }

  const response = await fetch("/upload_chunk", {
    method: "POST",
    body: formData,
  });

  return await response.json();
}

async function startLiveRecording() {
  try {
    updateLiveStatus("Requesting microphone...");
    updateTranscriptBox("");
    firstChunk = true;

    liveStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });

    // Prefer Opus in WebM when the browser supports it.
    const options = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
      ? { mimeType: "audio/webm;codecs=opus" }
      : { mimeType: "audio/webm" };

    liveRecorder = new MediaRecorder(liveStream, options);

    liveRecorder.onstart = () => {
      updateLiveStatus("Recording and streaming chunks...");
      startLiveBtn.disabled = true;
      stopLiveBtn.disabled = false;
      startTranscriptPolling();
    };

    liveRecorder.ondataavailable = async (event) => {
      if (!event.data || event.data.size <= 0) {
        return;
      }

      try {
        updateLiveStatus("Sending chunk for transcription...");
        const payload = await uploadChunk(event.data);

        if (payload.status !== "success") {
          updateLiveStatus(payload.message || payload.error || "Chunk transcription failed.");
          return;
        }

        updateTranscriptBox(payload.live_transcript);
        updateLiveStatus(`Live transcript updated (${payload.chunks_processed} chunks).`);
      } catch (error) {
        console.error(error);
        updateLiveStatus(`Error: ${error.message}`);
      }
    };

    liveRecorder.onstop = () => {
      if (liveStream) {
        liveStream.getTracks().forEach((track) => track.stop());
        liveStream = null;
      }

      startLiveBtn.disabled = false;
      stopLiveBtn.disabled = true;
      updateLiveStatus("Recording stopped.");
      stopTranscriptPolling();
    };

    // A 5-second timeslice gives near-real-time updates without flooding Flask.
    liveRecorder.start(5000);
  } catch (error) {
    console.error(error);
    updateLiveStatus(`Microphone error: ${error.message}`);
  }
}

function stopLiveRecording() {
  if (liveRecorder && liveRecorder.state !== "inactive") {
    liveRecorder.stop();
  }
}

if (startLiveBtn && stopLiveBtn) {
  startLiveBtn.addEventListener("click", startLiveRecording);
  stopLiveBtn.addEventListener("click", stopLiveRecording);
}
