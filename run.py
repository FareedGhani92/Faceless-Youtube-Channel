"""Produce ONE video — the command you use to test the pipeline.

Examples:
    python run.py                       # auto-pick a topic, render locally (no upload)
    python run.py --title "Why Nvidia Became a Trillion-Dollar Company"
    python run.py --upload              # also upload (respects config privacy)
    python run.py --keep-work           # keep the scratch folder for debugging
"""
import argparse

from src import pipeline


def main():
    ap = argparse.ArgumentParser(description="Produce one faceless YouTube video.")
    ap.add_argument("--title", help="Force a specific topic title.")
    ap.add_argument("--niche", help="Niche key (e.g. ai_tech_stories).")
    ap.add_argument("--upload", action="store_true",
                    help="Upload after rendering (overrides config).")
    ap.add_argument("--keep-work", action="store_true",
                    help="Keep the per-video scratch folder.")
    ap.add_argument("--style", choices=["footage", "sketch"],
                    help="Video style (default: random from active styles).")
    args = ap.parse_args()

    result = pipeline.produce_one(
        title=args.title,
        niche=args.niche,
        do_upload=args.upload,
        keep_work=args.keep_work,
        style=args.style,
    )
    if result["ok"]:
        print("\n✅ SUCCESS")
        print("   ", result["video"])
        if result.get("url"):
            print("   ", result["url"])
    else:
        print("\n❌ FAILED:", result["error"])
        raise SystemExit(1)


if __name__ == "__main__":
    main()
