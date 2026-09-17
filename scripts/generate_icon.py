"""landing/assets/app_icon.png をマスターに、app_icon.ico / app_icon_tray.png を生成する（app_icon.png は同解像度なら再エンコードのみ）。"""
from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

try:
    from PIL import Image, ImageFilter
except ImportError as e:
    raise SystemExit("Install Pillow: pip install Pillow") from e

# Windows タスクバー用に複数サイズを入れる（不足すると拡大縮小でぼやける）
# Win11 の中間 DPI 向けに 72 / 96 / 36 / 28 を足す（公式推奨に近い多段階）
_ICO_SIZES: tuple[int, ...] = (
    256,
    128,
    96,
    72,
    64,
    48,
    40,
    36,
    32,
    28,
    24,
    20,
    16,
)

# トレイ: 高 DPI で 32〜64px 相当に縮小表示される。十分な一辺のソース + 段階縮小でぼかしを防ぐ（Electron/Shell も大きい PNG を受け取れる）。
# 512 → 1024: Windows 11 高 DPI 通知領域で粗さの報告が多い解像度に引き上げ可能。
# 1080 のままだとメモリと一部環境の縮小品質のバラつきがあるため、専用レンダで出す（既定 1024px）。
_TRAY_PX = 1024


def polish_tray_bitmap(im: Image.Image, size: int) -> Image.Image:
    """トレイ表示用: 縮小後にごく弱いアンシャープ（強すぎるとギザつく）。"""
    out = downscale(im, size)
    if size >= 192:
        out = out.filter(ImageFilter.UnsharpMask(radius=0.28, percent=28, threshold=4))
    elif size >= 96:
        out = out.filter(ImageFilter.UnsharpMask(radius=0.35, percent=35, threshold=3))
    return out


def load_master(path: Path) -> Image.Image:
    if not path.is_file():
        raise SystemExit(f"マスター画像が見つかりません: {path}")
    im = Image.open(path).convert("RGBA")
    if im.size[0] != im.size[1]:
        print(f"警告: マスターが正方形ではありません ({im.size[0]}×{im.size[1]})。そのまま縮小します。", file=sys.stderr)
    return im


def apply_inner_scale(im: Image.Image, scale: float) -> Image.Image:
    """ロゴを縮小して同サイズの透明キャンバス中央に置く（タスクバー円形マスク周りの余白用）。"""
    if scale >= 1.0:
        return im
    if scale <= 0:
        raise SystemExit("--inner-scale は 0 より大きく 1.0 以下である必要があります。")
    w, h = im.size
    nw = max(1, round(w * scale))
    nh = max(1, round(h * scale))
    if w == h:
        small = downscale(im, nw)
    else:
        small = im.resize((nw, nh), Image.Resampling.LANCZOS, reducing_gap=2.0)
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    x, y = (w - nw) // 2, (h - nh) // 2
    canvas.paste(small, (x, y), small)
    return canvas


def downscale(im: Image.Image, size: int) -> Image.Image:
    """大きな一発縮小を避け、Pillow の段階的縮小でエッジを保つ。"""
    if im.size[0] == size and im.size[1] == size:
        return im.copy()
    try:
        return im.resize((size, size), Image.Resampling.LANCZOS, reducing_gap=2.0)
    except TypeError:
        return im.resize((size, size), Image.Resampling.LANCZOS)


def polish_small_icon(im: Image.Image, size: int) -> Image.Image:
    """タスクバー／トレイ向けの極小サイズだけ軽くアンシャープ（強すぎない）。"""
    if size > 56:
        return im
    return im.filter(ImageFilter.UnsharpMask(radius=0.45, percent=85, threshold=2))


def raster_for_size(im: Image.Image, size: int) -> Image.Image:
    return polish_small_icon(downscale(im, size), size)


def save_png_master_scaled(im: Image.Image, path: str, size: int) -> None:
    mw, mh = im.size
    if mw == size and mh == size:
        im.save(path, "PNG", optimize=True)
    elif size > mw:
        print(f"警告: 要求サイズ {size} がマスター {mw}px より大きい。拡大せずマスター解像度で保存します。", file=sys.stderr)
        im.save(path, "PNG", optimize=True)
    else:
        raster_for_size(im, size).save(path, "PNG", optimize=True)


def save_ico(im: Image.Image, path: str, sizes: tuple[int, ...] = _ICO_SIZES) -> None:
    images = [raster_for_size(im, s) for s in sizes]
    images[0].save(
        path,
        format="ICO",
        sizes=[(s, s) for s in sizes],
        append_images=images[1:],
    )


def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    default_png = repo_root / "landing" / "assets" / "app_icon.png"
    p = argparse.ArgumentParser(
        description="app_icon.png を正として app_icon.ico / app_icon_tray.png を書き出す。",
    )
    p.add_argument(
        "--src",
        type=Path,
        default=default_png,
        help="マスター PNG（既定: landing/assets/app_icon.png）",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=default_png,
    )
    p.add_argument(
        "--ico",
        type=Path,
        default=repo_root / "landing" / "assets" / "app_icon.ico",
    )
    p.add_argument(
        "--tray",
        type=Path,
        default=repo_root / "landing" / "assets" / "app_icon_tray.png",
        help="システムトレイ用 PNG（既定 1024px）",
    )
    p.add_argument(
        "--tray-px",
        type=int,
        default=_TRAY_PX,
        help="トレイ用 PNG の一辺（既定 1024）",
    )
    p.add_argument(
        "--size",
        type=int,
        default=1080,
        help="app_icon.png の一辺（既定 1080＝マスターと同解像度で劣化なし）",
    )
    p.add_argument(
        "--inner-scale",
        type=float,
        default=1.0,
        metavar="S",
        help="1.0 未満でロゴを縮小し外周に透明余白（例: 0.88）。二度適用しないこと（既定 1.0）",
    )
    args = p.parse_args()

    master = load_master(args.src.resolve())
    master = apply_inner_scale(master, args.inner_scale)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    out_path = args.out.resolve()
    src_path = args.src.resolve()
    if out_path == src_path:
        fd, tmp = tempfile.mkstemp(suffix=".png", dir=out_path.parent)
        os.close(fd)
        tmp_path = Path(tmp)
        try:
            save_png_master_scaled(master, str(tmp_path), args.size)
            os.replace(tmp_path, out_path)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
    else:
        save_png_master_scaled(master, str(args.out), args.size)
    save_ico(master, str(args.ico))
    polish_tray_bitmap(master, args.tray_px).save(str(args.tray), "PNG", optimize=True)
    # Windows 通知領域: 数千 px の 1 枚 PNG だけを渡すと 16px 相当へ誤スケールされ極端に滲む。
    # Electron: 同フォルダに voxera_notify@2x.png を置き、new Tray('…/voxera_notify.png') で多解像度を解決
    # （native-image#supported-formats の Small icon 帯: 32 相当＋@2x）。
    assets_dir = args.out.parent
    n32 = assets_dir / "voxera_notify.png"
    n64 = assets_dir / "voxera_notify@2x.png"
    polish_tray_bitmap(master, 32).save(str(n32), "PNG", optimize=True)
    polish_tray_bitmap(master, 64).save(str(n64), "PNG", optimize=True)
    print(
        f"Wrote {args.out} ({args.size}×{args.size} 相当), "
        f"{args.tray} ({args.tray_px}×{args.tray_px}), "
        f"{n32.name} (32), {n64.name} (64), "
        f"{args.ico} ({len(_ICO_SIZES)} sizes) from {args.src}",
    )


if __name__ == "__main__":
    main()
