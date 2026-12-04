"""Delete videos from your YouTube channel by video ID.

Needs the youtube.force-ssl scope — run `python authorize.py` first to re-approve
(the upload-only token cannot delete). PERMANENT and irreversible.

Usage:
    python delete_videos.py --sketch          # delete all locally-known sketch uploads
    python delete_videos.py VIDID1 VIDID2 ...  # delete specific video IDs
    python delete_videos.py --sketch --dry-run # just list what would be deleted
"""
import argparse
import glob
import json

from src import config, youtube_upload


def _sketch_ids() -> list[tuple[str, str]]:
    out = []
    for f in sorted(glob.glob(str(config.OUTPUT_DIR / "*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        vid = d.get("youtube_id") or (d.get("url", "").rsplit("/", 1)[-1] or None)
        if d.get("style") == "sketch" and vid:
            out.append((vid, d.get("title", "")))
    return out


def main():
    ap = argparse.ArgumentParser(description="Delete YouTube videos by ID.")
    ap.add_argument("ids", nargs="*", help="Explicit video IDs to delete.")
    ap.add_argument("--sketch", action="store_true",
                    help="Delete all locally-known sketch-style uploads.")
    ap.add_argument("--dry-run", action="store_true", help="List only; don't delete.")
    args = ap.parse_args()

    targets: list[tuple[str, str]] = [(i, "") for i in args.ids]
    if args.sketch:
        targets += _sketch_ids()
    # de-dup by id, preserve titles
    seen, uniq = set(), []
    for vid, title in targets:
        if vid and vid not in seen:
            seen.add(vid)
            uniq.append((vid, title))

    if not uniq:
        print("Nothing to delete.")
        return

    print(f"Targets ({len(uniq)}):")
    for vid, title in uniq:
        print(f"  {vid}  |  {title}")

    if args.dry_run:
        print("\n(dry run — nothing deleted)")
        return

    yt = youtube_upload.get_service()
    ok = 0
    for vid, title in uniq:
        try:
            yt.videos().delete(id=vid).execute()
            print(f"DELETED  {vid}  {title}")
            ok += 1
        except Exception as e:  # noqa: BLE001
            print(f"FAILED   {vid}  {title}  -> {e}")
    print(f"\nDone: {ok}/{len(uniq)} deleted.")


if __name__ == "__main__":
    main()
