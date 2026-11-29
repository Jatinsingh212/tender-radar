import subprocess, time, sys
KAGGLE = r"C:\Users\HP\AppData\Local\Programs\Python\Python311\Scripts\kaggle.exe"
for i in range(60):
    try:
        out = subprocess.run([KAGGLE, "kernels", "status", "flummox/stategep-finetune"],
                             capture_output=True, text=True, timeout=60).stdout
        st = out.strip().split('"')[-2] if '"' in out else out.strip()
        print(f"[{i}] {st}", flush=True)
        if "COMPLETE" in st:
            r = subprocess.run([KAGGLE, "kernels", "output", "flummox/stategep-finetune",
                                "-p", "kaggle_out_gep"], capture_output=True, text=True, timeout=600)
            print("download rc:", r.returncode, (r.stdout + r.stderr)[-500:], flush=True)
            break
        if "ERROR" in st or "CANCEL" in st:
            print("BAD STATUS, stop waiting", flush=True)
            break
    except Exception as e:
        print(f"[{i}] wait err: {e}", flush=True)
    time.sleep(60)
