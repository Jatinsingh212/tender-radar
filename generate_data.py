"""Generate a labelled text-CAPTCHA dataset. The label is the filename: <text>_<n>.png

--style simple      : the `captcha` library's own style and fonts
--style simplefonts : the `captcha` library's distortions with fonts from hard_captcha's pool
--style hard        : hard_captcha.py - many fonts, warping, noise, colours, degradations
--style mixed       : 15% simple + 15% simplefonts + 70% hard
Set CAPTCHA_FONT_SPLIT=heldout to render only with font families never used in training.
"""
import argparse
import os
import random

from captcha.image import ImageCaptcha

from config import CHARSET, IMG_HEIGHT, IMG_WIDTH, MAX_LEN, MIN_LEN

CONFUSABLE = "0o1linmg9q5sceuvz2b6"  # look-alike characters behind most remaining errors

MIX = {"simple": {"simple": 1.0}, "simplefonts": {"simplefonts": 1.0}, "hard": {"hard": 1.0},
       "mixed": {"simple": 0.15, "simplefonts": 0.15, "hard": 0.7}}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="data/train")
    p.add_argument("--count", type=int, default=20000)
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--start", type=int, default=0, help="first file number (for parallel generators)")
    p.add_argument("--style", choices=list(MIX), default="simple")
    p.add_argument("--min-len", type=int, default=MIN_LEN)
    p.add_argument("--max-len", type=int, default=MAX_LEN)
    p.add_argument("--confusable-share", type=float, default=0.0,
                   help="share of texts built mostly from look-alike characters (hard-example mining)")
    args = p.parse_args()

    rng = random.Random(args.seed)
    os.makedirs(args.out, exist_ok=True)
    mix = MIX[args.style]
    gens = {}
    if "simple" in mix:
        gens["simple"] = ImageCaptcha(width=IMG_WIDTH, height=IMG_HEIGHT)
    if "simplefonts" in mix or "hard" in mix:
        import hard_captcha
        if "simplefonts" in mix:
            # a few pools of fonts so each ImageCaptcha instance stays small and fast
            pools = [rng.sample(hard_captcha.FONTS, min(4, len(hard_captcha.FONTS))) for _ in range(40)]
            gens["simplefonts"] = [ImageCaptcha(width=IMG_WIDTH, height=IMG_HEIGHT, fonts=pool) for pool in pools]
    kinds, weights = zip(*mix.items())

    for n in range(args.start, args.start + args.count):
        k = rng.randint(args.min_len, args.max_len)
        if rng.random() < args.confusable_share:  # mostly characters the models mix up, e.g. 0/o, 1/l/i, n/m
            text = "".join(rng.choice(CONFUSABLE) if rng.random() < 0.75 else rng.choice(CHARSET) for _ in range(k))
        else:
            text = "".join(rng.choices(CHARSET, k=k))
        path = os.path.join(args.out, f"{text}_{n}.png")
        kind = rng.choices(kinds, weights)[0]
        if kind == "hard":
            hard_captcha.make(text, rng, IMG_WIDTH, IMG_HEIGHT).save(path)
        elif kind == "simplefonts":
            rng.choice(gens["simplefonts"]).generate_image(text).save(path)
        else:
            gens["simple"].write(text, path)
        if (n + 1 - args.start) % 2000 == 0:
            print(f"{n + 1 - args.start}/{args.count}")
    print(f"Wrote {args.count} images to {args.out}")


if __name__ == "__main__":
    main()
