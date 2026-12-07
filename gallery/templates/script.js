"use strict";

const gallery = document.getElementById("gallery");
const status = document.getElementById("status");
const dialog = document.getElementById("lightbox");
const image = document.getElementById("full-image");
const caption = document.getElementById("caption");
const download = document.getElementById("download");
let photos = [];
let current = 0;

function showPhoto(index) {
  current = (index + photos.length) % photos.length;
  const photo = photos[current];
  image.src = photo.display;
  image.alt = photo.name;
  caption.textContent = `${current + 1} / ${photos.length} — ${photo.name}`;
  download.href = photo.original;
  download.download = photo.name;
}

document.getElementById("previous").addEventListener("click", () => showPhoto(current - 1));
document.getElementById("next").addEventListener("click", () => showPhoto(current + 1));
document.getElementById("close").addEventListener("click", () => dialog.close());
dialog.addEventListener("click", event => {
  if (event.target === dialog) dialog.close();
});
dialog.addEventListener("keydown", event => {
  if (event.key === "ArrowLeft") showPhoto(current - 1);
  if (event.key === "ArrowRight") showPhoto(current + 1);
});

fetch("gallery.json")
  .then(response => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  })
  .then(data => {
    photos = data;
    for (const [index, photo] of photos.entries()) {
      const button = document.createElement("button");
      button.className = "photo";
      button.type = "button";
      button.setAttribute("aria-label", `View ${photo.name}`);
      const thumbnail = document.createElement("img");
      thumbnail.src = photo.thumbnail;
      thumbnail.alt = photo.name;
      thumbnail.loading = "lazy";
      thumbnail.decoding = "async";
      button.append(thumbnail);
      button.addEventListener("click", () => {
        showPhoto(index);
        dialog.showModal();
      });
      gallery.append(button);
    }
    status.textContent = photos.length ? "" : "This album has no photos.";
  })
  .catch(error => {
    console.error("Could not load gallery", error);
    status.textContent = "Could not load photos. Please refresh or try again later.";
  });
