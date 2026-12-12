from pathlib import Path
from PIL import Image, ImageDraw


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    assets = root / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    size = 256
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Rounded dark obsidian tile
    draw.rounded_rectangle([8, 8, size - 9, size - 9], radius=56, fill=(14, 14, 16, 255), outline=(49, 49, 54, 255), width=4)
    # Outer cyan telemetry ring
    draw.ellipse([54, 54, size - 55, size - 55], outline=(86, 168, 201, 255), width=14)
    # Inner harmonic ring
    draw.ellipse([88, 88, size - 89, size - 89], outline=(86, 168, 201, 130), width=6)
    # Core active pulse dot
    draw.ellipse([112, 112, size - 113, size - 113], fill=(86, 168, 201, 255))

    png_path = assets / "icon.png"
    ico_path = assets / "icon.ico"
    img.save(png_path, format="PNG")
    img.save(ico_path, format="ICO", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print(f"Generated {png_path} and {ico_path}")


if __name__ == "__main__":
    main()
