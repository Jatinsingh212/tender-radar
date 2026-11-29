"""Test real CAPTCHA HTTP solver API with real images."""
import glob
import os
import requests

ROOT = os.path.dirname(os.path.abspath(__file__))
API_URL = "http://127.0.0.1:8000/solve"

def main():
    print("=" * 65)
    print("TESTING REAL CAPTCHA SOLVER HTTP API (POST /solve)")
    print("=" * 65)

    test_images = sorted(glob.glob(os.path.join(ROOT, "data/real_eval/fournierp/test/*.png")))[:8]
    if not test_images:
        print("No test images found.")
        return

    print(f"Testing {len(test_images)} real CAPTCHA images against live API at {API_URL}...\n")
    correct = 0
    total_ms = 0

    for path in test_images:
        filename = os.path.basename(path)
        true_label = os.path.splitext(filename)[0].split("_")[0]

        with open(path, "rb") as f:
            files = {"image": (filename, f, "image/png")}
            r = requests.post(f"{API_URL}?mode=fast", files=files)
            r.raise_for_status()
            data = r.json()

        pred_text = data.get("text")
        conf = data.get("confidence", 0)
        accepted = data.get("accepted", False)
        ms = data.get("ms", 0)
        total_ms += ms

        is_match = (pred_text == true_label)
        if is_match:
            correct += 1

        status = "MATCH [OK]" if is_match else "MISMATCH [FAIL]"
        print(f"File: {filename:15} | True: '{true_label:5}' -> Solved: '{pred_text:5}' | Conf: {conf*100:5.1f}% | Accepted: {str(accepted):5} | Latency: {ms:5.1f}ms | {status}")

    acc = (correct / len(test_images)) * 100
    avg_ms = total_ms / len(test_images)
    print("\n" + "-" * 65)
    print(f"API Accuracy: {correct}/{len(test_images)} ({acc:.1f}%) | Avg Latency: {avg_ms:.1f} ms/image")
    print("-" * 65)


if __name__ == "__main__":
    main()
