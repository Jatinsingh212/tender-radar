"""Ensemble combination rule (pure Python, no PyTorch): confidence-weighted string + character voting.

preds: list of (text, [confidence per character]) - one entry per voter (model, or model x view).
params: {"w": [weight per voter], "alpha": ..., "beta": ..., "charvote": bool}  (tuned by differential evolution)
  1. every distinct predicted string scores  sum_m  w_m * seq_conf_m ** alpha  (voters agreeing add up),
  2. if char voting is on, voters whose prediction has the winning length vote per position with
     w_m * char_conf ** beta, which can fix a single wrong character that one voter got right.
"""


def combine(preds, params):
    return combine_scored(preds, params)[0]


def combine_scored(preds, params):
    """Like combine(), plus a confidence in [0, 1]: the weight share of voters that read exactly this answer,
    times their weighted mean sequence confidence. (Calibrated: at the threshold chosen for 99% target accuracy
    it is 99.2% accurate on held-out images; a plain vote share saturates at 1.0 and cannot separate cases.)"""
    text, _ = _combine_vote(preds, params)
    w = params["w"]
    sup = [(wi, _seqconf(c)) for wi, (t, c) in zip(w, preds) if t == text and wi > 0]
    total = sum(wi for wi in w if wi > 0) or 1.0
    support = sum(wi for wi, _ in sup)
    conf = (support / total) * (sum(wi * s for wi, s in sup) / support) if support and text else 0.0
    return text, conf


def _seqconf(confs):
    p = 1.0
    for c in confs:
        p *= max(c, 1e-6)
    return p


def _combine_vote(preds, params):
    w, alpha, beta = params["w"], params["alpha"], params["beta"]
    scores = {}
    for wm, (text, confs) in zip(w, preds):
        seq = 1.0
        for c in confs:
            seq *= max(c, 1e-6)
        scores[text] = scores.get(text, 0.0) + wm * seq ** alpha
    best = max(scores, key=scores.get)
    total = sum(scores.values()) or 1.0
    share = scores[best] / total
    if not params["charvote"] or not best:
        return best, share
    voters = [(wm, t, c) for wm, (t, c) in zip(w, preds) if len(t) == len(best)]
    if len(voters) < 2:
        return best, share
    chars, conf = [], sum(scores.get(t, 0.0) for t in {t for _, t, _ in voters}) / total  # share with the right length
    for i in range(len(best)):
        votes = {}
        for wm, t, c in voters:
            votes[t[i]] = votes.get(t[i], 0.0) + wm * max(c[i], 1e-6) ** beta
        ch = max(votes, key=votes.get)
        chars.append(ch)
        conf *= votes[ch] / (sum(votes.values()) or 1.0)
    return "".join(chars), conf
