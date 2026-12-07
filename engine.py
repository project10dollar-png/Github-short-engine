#!/usr/bin/env python3
import argparse, os, subprocess, sys
from pathlib import Path
import requests

def run(cmd):
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, check=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--url", required=True)
    p.add_argument("--out", default="output")
    p.add_argument("--duration", type=int, default=45)
    p.add_argument("--starts", required=True, help="Four comma-separated start offsets in seconds")
    a=p.parse_args()
    if not a.url.startswith("https://"):
        raise SystemExit("Only HTTPS source URLs are accepted")
    starts=[int(x.strip()) for x in a.starts.split(",")]
    if len(starts)!=4 or any(x<0 for x in starts):
        raise SystemExit("--starts must contain exactly four non-negative offsets")
    if not 15 <= a.duration <= 180:
        raise SystemExit("Duration must be between 15 and 180 seconds")
    out=Path(a.out); out.mkdir(parents=True, exist_ok=True)
    source=Path("source-video")
    with requests.get(a.url, stream=True, timeout=(30,300)) as r:
        r.raise_for_status()
        total=0
        with source.open("wb") as f:
            for chunk in r.iter_content(1024*1024):
                if chunk:
                    total+=len(chunk)
                    if total>2*1024*1024*1024:
                        raise SystemExit("Source exceeds the 2 GiB safety limit")
                    f.write(chunk)
    for i,start in enumerate(starts,1):
        target=out/f"short-{i}.mp4"
        vf="scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920"
        run(["ffmpeg","-hide_banner","-y","-ss",str(start),"-i",str(source),
             "-t",str(a.duration),"-vf",vf,"-c:v","libx264","-preset","veryfast",
             "-crf","23","-c:a","aac","-b:a","128k","-movflags","+faststart",str(target)])
    source.unlink(missing_ok=True)
    print("Created four vertical clips in", out)

if __name__=="__main__":
    main()
