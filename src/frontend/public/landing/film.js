/* #film on the landing page: one button plays, pauses and replays the launch film, a second turns
   its sound on and off. The kit's video-inview part starts the film, muted, when it comes into view,
   pauses it off screen and never restarts it after it ends, so it plays once unless the visitor asks. */
(() => {
  const LABELS = { play: "Play the film", pause: "Pause the film", replay: "Play the film again" };
  for (const root of document.querySelectorAll("[data-film]")) {
    if (root.dataset.filmReady) continue;
    root.dataset.filmReady = "1";
    const video = root.querySelector("video");
    const play = root.querySelector("[data-film-play]");
    const sound = root.querySelector("[data-film-sound]");
    if (!video || !play || !sound) continue;

    const showPlay = () => {
      const state = video.ended ? "replay" : video.paused ? "play" : "pause";
      play.dataset.state = state;
      play.setAttribute("aria-label", LABELS[state]);
    };
    const showSound = () => {
      sound.setAttribute("aria-pressed", String(!video.muted));
      sound.setAttribute("aria-label", video.muted ? "Turn sound on" : "Turn sound off");
    };

    // play() after the end starts the film again from the beginning (HTML media spec), so no seek here.
    play.addEventListener("click", () => {
      if (video.paused) video.play().catch(() => {});
      else video.pause();
    });
    sound.addEventListener("click", () => {
      video.muted = !video.muted;
      showSound();
    });
    for (const type of ["play", "pause", "ended", "emptied"]) video.addEventListener(type, showPlay);
    video.addEventListener("volumechange", showSound);

    showPlay();
    showSound();
    play.hidden = false;
    sound.hidden = false;
  }
})();
