"""Rebuild zoom-safe architectural paths from the bundled 1024-unit radar PNGs."""
from pathlib import Path
import json

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[1] / "public" / "radars"


def outline(mask, min_area=5.0, tolerance=0.66):
    polygons, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    commands = []
    for contour in polygons:
        if cv2.contourArea(contour) < min_area:
            continue
        if len(contour) >= 9:
            cx, cy, w, h = cv2.boundingRect(contour)
            if 9 <= w <= 97 and .94 <= w / h <= 1.06:
                center = np.array([cx + (w - 1) / 2, cy + (h - 1) / 2])
                radii = np.linalg.norm(contour[:, 0] - center, axis=1)
                r = radii.mean()
                if radii.std() / r < .046 and np.max(np.abs(radii - r)) < r * .112:
                    x, y = center
                    commands.append(f"M{x-r:.1f},{y:.1f}a{r:.1f},{r:.1f} 0 1,0 {r*2:.1f},0a{r:.1f},{r:.1f} 0 1,0 {-r*2:.1f},0Z")
                    continue
        points = cv2.approxPolyDP(contour, tolerance, True).reshape(-1, 2)
        if len(points) >= 3:
            commands.append("M" + " ".join(f"{x},{y}" for x, y in points) + "Z")
    return "".join(commands)


def surfaces(file):
    image = cv2.imdecode(np.fromfile(file, np.uint8), cv2.IMREAD_UNCHANGED)
    solid = image[:, :, 3] >= 99
    bgr = cv2.bilateralFilter(image[:, :, :3], 5, 11, 2)
    light = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    # Percentiles adapt to the different materials in each of the eleven plates.
    levels = np.unique(np.percentile(light[solid], [6, 16, 28, 40, 54, 67, 80, 91, 97]).astype(int))
    layers = [outline((light >= threshold) & solid) for threshold in levels]
    # Interior walls, crates and curved tank wells come from real colour boundaries.
    # The edge mask is traced as a filled ribbon, retaining corners and rounded ends.
    channels = cv2.split(bgr)
    grad = np.maximum.reduce([cv2.morphologyEx(c, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)) for c in channels])
    inner = cv2.erode(solid.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    ink = outline((grad >= 31) & inner, 2.5, .53)
    warm = (bgr[:, :, 2].astype(int) - bgr[:, :, 0].astype(int) > 33) & solid
    return dict(footprint=outline(solid), surfaces=layers, ink=ink, material=outline(warm))


if __name__ == "__main__":
    destination = ROOT / "geometry"
    destination.mkdir(exist_ok=True)
    for file in sorted(ROOT.glob("*.png")):
        data = surfaces(file)
        (destination / (file.stem + ".json")).write_text(json.dumps(data, separators=(",", ":")), encoding="utf8")
