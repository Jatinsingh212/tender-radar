"""Collect public labelled text-CAPTCHA datasets (attached as Kaggle inputs) into
data/real/<name>/{train,test}/<label>_<n>.<ext> (symlinks, no copying).

Only images whose label uses CHARSET (digits + lowercase) are kept, so mixed-case datasets
contribute their all-lowercase/digit subset. Each source is de-duplicated and split 90/10.

    python real_datasets.py [--input /kaggle/input] [--out data/real]
"""
import argparse
import csv
import glob
import os
import random
import shutil

from config import CHARSET

IMG_EXT = (".png", ".jpg", ".jpeg")
# name, kaggle dataset, how labels are stored
SOURCES = [
    ("fournierp", "fournierp/captcha-version-2-images", "stem"),
    ("johnbergmann", "johnbergmann/captcha-image-dataset", "after_underscore"),
    ("famadio", "famadio/captcha-2-text", "stem"),
    ("tomtillo", "tomtillo/5000-labelled-captcha-for-deeplearning", "tomtillo_csv"),
    ("samoilov", "samoilovmikhail/captcha-100k-dataset", "samoilov_csv"),
    ("akashguna", "akashguna/large-captcha-dataset", "stem"),
    ("parsasam", "parsasam/captcha-dataset", "stem"),
    ("khushipitroda", "khushipitroda/1-lac-captcha-dataset", "stem"),
    # added in v11 (each source is split independently, so the existing test splits do not change)
    ("kaushikmetha", "kaushikmetha/captcha-images", "stem"),
    ("huthayfahodeb", "huthayfahodeb/captcha-dataset", "csv:captcha_data.csv:image_path:solution"),
]
# NOT used: mrigaankjaswal/*, alizahidraja/*, luckyhero613/* are copies of fournierp (would leak its test split)


def find_root(input_dir, slug, how=""):
    """Folder of an attached dataset. Different owners can use the same dataset name (parsasam/captcha-dataset
    and huthayfahodeb/captcha-dataset), so prefer the owner-specific path, and for CSV-labelled datasets
    require the folder to contain the labels file."""
    owner, name = slug.split("/")
    marker = how.split(":")[1] if how.startswith("csv:") else None

    others = [h.split(":")[1] for _, s, h in SOURCES if h.startswith("csv:") and s != slug]

    def has(d, f):
        return bool(glob.glob(os.path.join(d, "**", f), recursive=True))

    def ok(d):  # right labels file present, and no other dataset's labels file
        return os.path.isdir(d) and (marker is None or has(d, marker)) and not any(has(d, m) for m in others)

    cands = [os.path.join(input_dir, "datasets", owner, name), os.path.join(input_dir, name)]
    cands += sorted(p for p in glob.glob(os.path.join(input_dir, "**", name + "*"), recursive=True) if os.path.isdir(p))
    for c in cands:
        if ok(c):
            return c
    return None


def images_under(root):
    return [p for p in glob.glob(os.path.join(root, "**", "*"), recursive=True) if p.lower().endswith(IMG_EXT)]


def pairs_for(root, how):
    """Yield (image_path, label)."""
    if how in ("stem", "after_underscore"):
        for p in images_under(root):
            stem = os.path.splitext(os.path.basename(p))[0]
            yield p, (stem.split("_", 1)[1] if how == "after_underscore" and "_" in stem else stem)
    elif how == "tomtillo_csv":
        by_name = {}
        for p in images_under(root):  # .../level_3/file_12.png
            by_name[(os.path.basename(os.path.dirname(p)), os.path.basename(p))] = p
        for csv_path in glob.glob(os.path.join(root, "**", "labels_level_*.csv"), recursive=True):
            level = "level_" + csv_path.rsplit("_", 1)[1].split(".")[0]
            with open(csv_path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    p = by_name.get((level, row["file_name"]))
                    if p:
                        yield p, row["label"]
    elif how == "samoilov_csv":
        by_name = {os.path.basename(p): p for p in images_under(root)}
        for csv_path in glob.glob(os.path.join(root, "**", "labels.csv"), recursive=True):
            with open(csv_path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    p = by_name.get(os.path.basename(row["image_path"]))
                    if p:
                        yield p, row["captcha_text"]
    elif how.startswith("csv:"):  # generic: csv:<file name>:<image column>:<label column>, matched by base name
        _, csv_name, img_col, lab_col = how.split(":")
        by_name = {os.path.basename(p): p for p in images_under(root)}
        for csv_path in glob.glob(os.path.join(root, "**", csv_name), recursive=True):
            with open(csv_path, newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):  # a missing column yields nothing instead of failing the run
                    p = by_name.get(os.path.basename(row.get(img_col) or ""))
                    if p and row.get(lab_col):
                        yield p, row[lab_col]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="/kaggle/input")
    ap.add_argument("--out", default="data/real")
    ap.add_argument("--test-share", type=float, default=0.1)
    ap.add_argument("--max-test", type=int, default=1000)
    args = ap.parse_args()

    shutil.rmtree(args.out, ignore_errors=True)
    summary = {}
    for name, slug, how in SOURCES:
        root = find_root(args.input, slug, how)
        if not root:
            print(f"{name:14s} not attached ({slug})")
            continue
        seen, items = set(), []
        total = 0
        for path, label in pairs_for(root, how):
            total += 1
            label = label.strip()
            if not (3 <= len(label) <= 10) or any(c not in CHARSET for c in label):
                continue
            key = (label, os.path.getsize(path))  # datasets often ship duplicate copies
            if key in seen:
                continue
            seen.add(key)
            items.append((path, label))
        items.sort()
        random.Random(0).shuffle(items)
        n_test = min(args.max_test, max(1, int(len(items) * args.test_share))) if items else 0
        for part, chunk in (("test", items[:n_test]), ("train", items[n_test:])):
            d = os.path.join(args.out, name, part)
            os.makedirs(d, exist_ok=True)
            for i, (path, label) in enumerate(chunk):
                dst = os.path.join(d, f"{label}_{i}{os.path.splitext(path)[1].lower()}")
                try:
                    os.symlink(os.path.abspath(path), dst)
                except OSError:
                    shutil.copy(path, dst)
        summary[name] = (len(items) - n_test, n_test)
        print(f"{name:14s} {total:7d} images -> {len(items):6d} usable ({len(items) - n_test} train / {n_test} test)")
    print("TOTAL", sum(a for a, _ in summary.values()), "train /", sum(b for _, b in summary.values()), "test")


if __name__ == "__main__":
    main()
