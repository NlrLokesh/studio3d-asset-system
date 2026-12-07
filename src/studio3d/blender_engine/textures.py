"""URP texture channel packing and Android texture validation using Pillow."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps


def is_power_of_two(value: int) -> bool:
    return value > 0 and (value & (value - 1)) == 0


def pack_urp_mask_map(
    metallic_path: Path,
    ao_path: Path,
    roughness_path: Path,
    output_path: Path,
    max_size: int = 1024,
) -> Path:
    """Pack Unity 6 URP Lit Mask Map: R=Metallic, G=AO, B=0, A=Smoothness (1-Roughness)."""
    with (
        Image.open(metallic_path) as m_img,
        Image.open(ao_path) as ao_img,
        Image.open(roughness_path) as r_img,
    ):
        target_w = min(m_img.width, max_size)
        target_h = min(m_img.height, max_size)
        size = (target_w, target_h)

        r_chan = m_img.convert("L").resize(size, Image.Resampling.BILINEAR)
        g_chan = ao_img.convert("L").resize(size, Image.Resampling.BILINEAR)
        b_chan = Image.new("L", size, color=0)
        rough_gray = r_img.convert("L").resize(size, Image.Resampling.BILINEAR)
        a_chan = ImageOps.invert(rough_gray)

        mask = Image.merge("RGBA", (r_chan, g_chan, b_chan, a_chan))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        mask.save(output_path, format="PNG")
    return output_path


def inspect_texture(image_path: Path) -> dict[str, int | bool]:
    """Inspect image dimensions and verify power-of-two sizing."""
    with Image.open(image_path) as img:
        w, h = img.size
    return {
        "width": w,
        "height": h,
        "power_of_two": is_power_of_two(w) and is_power_of_two(h),
    }
