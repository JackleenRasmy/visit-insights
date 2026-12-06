/* Note input: type, upload a document, or record voice.
   Documents/recordings are sent to the server, converted to text, and the text is
   placed in the notes box for the advisor to review before saving. */
(function () {
  "use strict";

  function fmtTime(s) {
    s = Math.floor(s);
    return String(Math.floor(s / 60)).padStart(2, "0") + ":" + String(s % 60).padStart(2, "0");
  }

  function extFor(mime) {
    if (/mp4|m4a|aac/.test(mime)) return ".m4a";
    if (/ogg/.test(mime)) return ".ogg";
    if (/wav/.test(mime)) return ".wav";
    return ".webm";
  }

  function init(root) {
    var form = root.closest("form");
    var textarea = root.querySelector("textarea");
    var idsInput = root.querySelector('input[name$="attachment_ids"]');
    var csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
    var extractUrl = root.dataset.extractUrl;
    var maxSeconds = parseInt(root.dataset.audioMaxSeconds || "900", 10);
    var $ = function (sel) { return root.querySelector(sel); };
    var progress = $("[data-progress]"), progressText = $("[data-progress-text]");
    var errorBox = $("[data-error]"), reviewBox = $("[data-review]"), chips = $("[data-attachments]");
    var busy = false;
    var extractedById = {};

    /* ---------- modes ---------- */
    function setMode(mode) {
      root.querySelectorAll(".seg-btn").forEach(function (b) {
        var on = b.dataset.mode === mode;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", on ? "true" : "false");
      });
      root.querySelectorAll(".ni-panel").forEach(function (p) { p.hidden = p.dataset.panel !== mode; });
      hideError();
    }
    root.querySelectorAll(".seg-btn").forEach(function (b) {
      b.addEventListener("click", function () { setMode(b.dataset.mode); });
    });

    /* ---------- helpers ---------- */
    function showError(msg) { errorBox.textContent = msg; errorBox.hidden = false; }
    function hideError() { errorBox.hidden = true; }
    function setBusy(on, text) {
      busy = on;
      progress.hidden = !on;
      if (text) progressText.textContent = text;
      form.querySelectorAll("button[type=submit]").forEach(function (b) { b.disabled = on; });
      root.querySelectorAll(".seg-btn, [data-rec-toggle], [data-rec-transcribe]").forEach(function (b) { b.disabled = on; });
    }
    function ids() { return idsInput.value ? idsInput.value.split(",").filter(Boolean) : []; }
    function setIds(list) { idsInput.value = list.join(","); }

    function addChip(data) {
      var chip = document.createElement("span");
      chip.className = "att-chip";
      chip.dataset.id = data.id;
      chip.dataset.kind = data.kind;
      chip.dataset.discardUrl = data.discard_url;
      var icon = data.kind === "audio"
        ? '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v5"/></svg>'
        : '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>';
      var meta = data.kind === "audio" && data.duration_seconds ? " · " + fmtTime(data.duration_seconds) : "";
      chip.innerHTML = icon + '<span class="att-name"></span><span class="att-meta"></span>' +
        '<button type="button" class="att-x" data-remove aria-label="Remove">×</button>';
      chip.querySelector(".att-name").textContent = data.name;
      chip.querySelector(".att-meta").textContent = meta;
      chips.appendChild(chip);
      updateCounts();
    }

    /* "N added" badge on the Upload document / Record voice cards */
    function updateCounts() {
      root.querySelectorAll("[data-count-for]").forEach(function (badge) {
        var n = chips.querySelectorAll('.att-chip[data-kind="' + badge.dataset.countFor + '"]').length;
        badge.textContent = n + " added";
        badge.hidden = n === 0;
        badge.closest(".method").classList.toggle("used", n > 0);
      });
    }
    updateCounts();

    chips.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-remove]");
      if (!btn || busy) return;
      var chip = btn.closest(".att-chip"), id = chip.dataset.id;
      var fd = new FormData(); fd.append("csrfmiddlewaretoken", csrf);
      fetch(chip.dataset.discardUrl, { method: "POST", body: fd, credentials: "same-origin" });
      setIds(ids().filter(function (x) { return x !== id; }));
      var t = extractedById[id];
      if (t && textarea.value.indexOf(t) !== -1) {
        textarea.value = textarea.value.replace(t, "").replace(/\n{3,}/g, "\n\n").trim();
        textarea.dispatchEvent(new Event("input"));
      }
      chip.remove();
      updateCounts();
      if (!ids().length) reviewBox.hidden = true;
    });

    /* ---------- upload & convert ---------- */
    function upload(file, kind) {
      hideError();
      setBusy(true, kind === "audio"
        ? "Converting your recording to text… this can take a minute or two."
        : "Reading the document…");
      var fd = new FormData();
      fd.append("csrfmiddlewaretoken", csrf);
      fd.append("file", file, file.name);
      fd.append("kind", kind);
      if (root.dataset.visitId) fd.append("visit_id", root.dataset.visitId);
      return fetch(extractUrl, { method: "POST", body: fd, credentials: "same-origin" })
        .then(function (r) {
          return r.json().catch(function () { return { error: "Unexpected server response (" + r.status + ")." }; })
            .then(function (j) { if (!r.ok) throw new Error(j.error || "Upload failed."); return j; });
        })
        .then(function (data) {
          setIds(ids().concat([String(data.id)]));
          addChip(data);
          if (data.text) {
            extractedById[data.id] = data.text;
            textarea.value = textarea.value.trim() ? textarea.value.trim() + "\n\n" + data.text : data.text;
            textarea.dispatchEvent(new Event("input"));
          }
          var msgs = ["Review and correct the text below before saving. It becomes a permanent note."]
            .concat(data.warnings || []);
          reviewBox.innerHTML = "";
          msgs.forEach(function (m, i) {
            var d = document.createElement("div"); d.textContent = (i ? "• " : "") + m;
            if (!i) d.style.fontWeight = "600";
            reviewBox.appendChild(d);
          });
          reviewBox.hidden = false;
          setMode("text");
          textarea.focus();
          textarea.scrollIntoView({ behavior: "smooth", block: "center" });
          return true;
        })
        .catch(function (err) { showError(err.message); return false; })
        .finally(function () { setBusy(false); });
    }

    root.querySelectorAll("input[data-file]").forEach(function (input) {
      input.addEventListener("change", function () {
        if (input.files[0]) upload(input.files[0], input.dataset.file);
        input.value = "";
      });
    });

    var dz = $("[data-dropzone]");
    ["dragenter", "dragover"].forEach(function (ev) {
      dz.addEventListener(ev, function (e) { e.preventDefault(); dz.classList.add("over"); });
    });
    ["dragleave", "drop"].forEach(function (ev) {
      dz.addEventListener(ev, function (e) { e.preventDefault(); dz.classList.remove("over"); });
    });
    dz.addEventListener("drop", function (e) {
      if (busy) return;
      var f = e.dataTransfer.files[0]; if (f) upload(f, "document");
    });

    /* ---------- voice recorder ---------- */
    var recBtn = $("[data-rec-toggle]"), recStatus = $("[data-rec-status]"), recTime = $("[data-rec-time]");
    var recLevel = $("[data-rec-level]"), recReview = $("[data-rec-review]"), recAudio = $("[data-rec-audio]");
    var recorder = null, stream = null, chunks = [], started = 0, timer = null, audioCtx = null, raf = null, blob = null;

    function stopMeter() {
      if (raf) cancelAnimationFrame(raf);
      if (audioCtx) audioCtx.close();
      raf = null; audioCtx = null; recLevel.style.width = "0";
    }

    function startMeter(s) {
      try {
        audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        var an = audioCtx.createAnalyser(); an.fftSize = 512;
        audioCtx.createMediaStreamSource(s).connect(an);
        var buf = new Uint8Array(an.fftSize);
        (function loop() {
          an.getByteTimeDomainData(buf);
          var peak = 0; for (var i = 0; i < buf.length; i++) peak = Math.max(peak, Math.abs(buf[i] - 128));
          recLevel.style.width = Math.min(100, peak * 1.6) + "%";
          raf = requestAnimationFrame(loop);
        })();
      } catch (e) { /* the meter is optional */ }
    }

    function startRecording() {
      if (!navigator.mediaDevices || !window.MediaRecorder) {
        showError("Recording isn't available here. Browsers only allow the microphone on a secure (https) " +
                  "connection. You can upload an audio file recorded on your phone instead.");
        return;
      }
      hideError();
      navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
        .then(function (s) {
          stream = s; chunks = []; blob = null;
          var mime = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"].find(function (m) {
            return MediaRecorder.isTypeSupported(m);
          });
          recorder = new MediaRecorder(s, mime ? { mimeType: mime } : undefined);
          recorder.ondataavailable = function (e) { if (e.data.size) chunks.push(e.data); };
          recorder.onstop = function () {
            stream.getTracks().forEach(function (t) { t.stop(); });
            stopMeter();
            blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
            recAudio.src = URL.createObjectURL(blob);
            recReview.hidden = false;
            recStatus.textContent = "Listen back if you like, then convert it to text.";
          };
          recorder.start(1000);
          started = Date.now();
          root.classList.add("recording");
          recBtn.setAttribute("aria-label", "Stop recording");
          recStatus.textContent = "Recording… tap again to stop.";
          recReview.hidden = true;
          timer = setInterval(function () {
            var secs = (Date.now() - started) / 1000;
            recTime.textContent = fmtTime(secs);
            if (secs >= maxSeconds) stopRecording();
          }, 250);
          startMeter(s);
        })
        .catch(function (err) {
          showError(err && err.name === "NotAllowedError"
            ? "Microphone access was blocked. Allow the microphone for this site in your browser settings, or upload an audio file."
            : "No microphone could be used. You can upload an audio file instead.");
        });
    }

    function stopRecording() {
      clearInterval(timer);
      root.classList.remove("recording");
      recBtn.setAttribute("aria-label", "Start recording");
      if (recorder && recorder.state !== "inactive") recorder.stop();
    }

    recBtn.addEventListener("click", function () {
      if (recorder && recorder.state === "recording") stopRecording(); else startRecording();
    });
    $("[data-rec-discard]").addEventListener("click", function () {
      blob = null; recReview.hidden = true; recTime.textContent = "00:00";
      recStatus.textContent = "Tap the microphone and describe your visit in Arabic or English.";
    });
    $("[data-rec-transcribe]").addEventListener("click", function () {
      if (!blob) return;
      var stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "-");
      var file = new File([blob], "voice-note-" + stamp + extFor(blob.type), { type: blob.type });
      upload(file, "audio").then(function (ok) {
        if (ok) { blob = null; recReview.hidden = true; recTime.textContent = "00:00"; }
      });
    });

    /* ---------- don't submit mid-way ---------- */
    form.addEventListener("submit", function (e) {
      if (busy || root.classList.contains("recording")) {
        e.preventDefault();
        showError("Please wait until the recording or file conversion has finished.");
      }
    });
  }

  document.querySelectorAll(".note-input").forEach(init);
})();
