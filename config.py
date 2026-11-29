import string

# Characters the model can read. Change this to match your CAPTCHAs, then retrain.
CHARSET = string.digits + string.ascii_lowercase
BLANK = 0  # CTC blank index; real characters start at 1
CHAR_TO_IDX = {c: i + 1 for i, c in enumerate(CHARSET)}
IDX_TO_CHAR = {i + 1: c for i, c in enumerate(CHARSET)}
NUM_CLASSES = len(CHARSET) + 1

# All images are resized to this before entering the model.
IMG_HEIGHT = 64
IMG_WIDTH = 192

# Label lengths used when generating synthetic data.
MIN_LEN = 4
MAX_LEN = 6
