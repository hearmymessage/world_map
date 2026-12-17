"""Command line interface: ``uv run world-map --help``."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .colouring import DEFAULT_PALETTE
from .data import RESOLUTIONS, download, load_countries
from .pipeline import MapConfig, WorldMap, build
from .projection import PROJECTIONS


def add_map_options(p: argparse.ArgumentParser, cutters: bool = False) -> None:
    g = p.add_argument_group("map options")
    g.add_argument("--resolution", choices=RESOLUTIONS, default="50m",
                   help="Natural Earth source resolution (default: 50m)")
    g.add_argument("--projection", choices=sorted(PROJECTIONS), default="natural-earth",
                   help="map projection (default: natural-earth)")
    g.add_argument("--width", type=float, default=2500.0, metavar="MM",
                   help="width of the whole map in mm (default: 2500)")
    if cutters:
        g.add_argument("--cutters", default="6.35,3.175", metavar="MM,MM",
                       help="comma-separated cutter diameters to build; the first is the "
                            "viewer's default (default: 6.35,3.175)")
    else:
        g.add_argument("--tool-diameter", type=float, default=6.35, metavar="MM",
                       help="cutter diameter in mm (default: 6.35)")
    g.add_argument("--min-area", type=float, default=8.0, metavar="MM2",
                   help="drop pieces smaller than this area in mm² (default: 8)")
    g.add_argument("--near", type=float, default=3.0, metavar="MM",
                   help="countries closer than this across water should also get "
                        "different colours (default: 3)")
    g.add_argument("--palette", default=",".join(DEFAULT_PALETTE),
                   help="comma-separated hex colours; the count sets the number of colours")
    g.add_argument("--exclude", default="", metavar="CODES",
                   help="comma-separated ADM0_A3 codes to leave out, e.g. ATA for Antarctica")
    g.add_argument("--data-dir", type=Path, default=Path("data"),
                   help="where source data is cached (default: ./data)")


def config_from(args: argparse.Namespace) -> MapConfig:
    palette = [c.strip() for c in args.palette.split(",") if c.strip()]
    return MapConfig(
        data_dir=args.data_dir,
        resolution=args.resolution,
        projection=args.projection,
        width_mm=args.width,
        tool_diameter=getattr(args, "tool_diameter", 6.35),
        min_area_mm2=args.min_area,
        near_mm=args.near,
        palette=palette,
        exclude={c.strip().upper() for c in args.exclude.split(",") if c.strip()},
    )


def resolve_codes(config: MapConfig, names: list[str]) -> list[str]:
    """Accept ADM0_A3 codes or (case-insensitive) country names."""
    countries = load_countries(config.data_dir, config.resolution, config.exclude)
    by_code = {c.code: c for c in countries}
    out = []
    for name in names:
        if name.upper() in by_code:
            out.append(name.upper())
            continue
        matches = [c for c in countries if c.name.lower() == name.lower()] or [
            c for c in countries if name.lower() in c.name.lower()
        ]
        if len(matches) != 1:
            options = ", ".join(f"{c.code} ({c.name})" for c in matches[:10]) or "none"
            sys.exit(f"'{name}' matches {len(matches)} countries: {options}")
        out.append(matches[0].code)
    return out


def summarise(wm: WorldMap) -> None:
    res = wm.results.values()
    counts = {s: sum(r.status == s for r in res) for s in ("ok", "reduced", "omitted")}
    cfg = wm.config
    w, h = wm.frame.bounds[2] - wm.frame.bounds[0], wm.frame.bounds[3] - wm.frame.bounds[1]
    print(f"Map: {cfg.projection}, {w:.0f} × {h:.0f} mm, "
          f"1:{wm.projection.scale_denominator:,.0f}, cutter Ø{cfg.tool_diameter:g} mm "
          f"(1 mm on the map ≈ {wm.projection.scale_denominator / 1e6:.1f} km)")
    print(f"Countries: {counts['ok']} ok, {counts['reduced']} with small pieces dropped, "
          f"{counts['omitted']} omitted (too small/narrow for the cutter)")
    omitted = sorted(r.code for r in res if r.status == "omitted")
    if omitted:
        print("  omitted: " + ", ".join(omitted))
    absorbed = [r for r in res if r.status == "omitted" and any("covered by" in n for n in r.notes)]
    for r in sorted(absorbed, key=lambda r: r.code):
        note = next(n for n in r.notes if "covered by" in n)
        print(f"  {r.code} ({wm.countries[r.code].name}) {note}")
    defects = sorted((r for r in res if r.defect_area > 0.01), key=lambda r: -r.defect_area)
    if defects:
        print("  uncuttable remainder (mm²): " +
              ", ".join(f"{r.code} {r.defect_area:.2f}" for r in defects))
    if wm.colouring:
        usage = wm.colouring.usage(len(cfg.palette))
        print(f"Colours: {len(cfg.palette)} -> usage {usage}; "
              f"{len(wm.colouring.conflicts('border'))} border clashes, "
              f"{len(wm.colouring.conflicts('near'))} near-neighbour clashes")
        for a, b in wm.colouring.conflicts("border"):
            print(f"  border clash: {a} / {b}")


def parse_cutters(text: str) -> list[float]:
    try:
        values = [float(v) for v in text.split(",") if v.strip()]
    except ValueError:
        sys.exit(f"--cutters must be comma-separated numbers, got {text!r}")
    if not values or any(v <= 0 for v in values):
        sys.exit("--cutters needs at least one positive diameter")
    return values


def cmd_build(args: argparse.Namespace) -> None:
    import dataclasses

    from .export import write_country_dxfs, write_country_zip, write_manifest, write_svg, write_world_dxf
    from .viewer import cutter_dir, write_site

    base_config = config_from(args)
    out: Path = args.out
    variants = []
    prefer = None
    for diameter in parse_cutters(args.cutters):
        config = dataclasses.replace(base_config, tool_diameter=diameter)
        print(f"\n== Cutter Ø{diameter:g} mm ==")
        t0 = time.time()
        wm = build(config, prefer_colours=prefer)
        print(f"Processed {len(wm.results)} countries in {time.time() - t0:.1f}s")
        summarise(wm)
        if wm.colouring:
            prefer = wm.colouring.colours  # keep colours stable across cutters
        d = out / cutter_dir(wm)
        write_svg(wm, d / "world_map.svg")
        write_world_dxf(wm, d / "world_map.dxf", include_original=args.include_original)
        offsets = write_country_dxfs(wm, d / "countries", include_original=args.include_original,
                                     keep_position=args.keep_position)
        write_manifest(wm, d / "countries.csv", offsets)
        write_country_zip(d / "countries", d / "countries.zip")
        print(f"Wrote {d}/: world_map.svg, world_map.dxf, countries/ ({len(offsets)} DXF files), "
              f"countries.zip, countries.csv")
        variants.append(wm)
    index = write_site(variants, out)
    print(f"\nViewer: {index} (open in a browser, or publish the {out}/ folder as a static site)")


def cmd_view(args: argparse.Namespace) -> None:
    from .plotting import plot_world

    wm = build(config_from(args))
    summarise(wm)
    plot_world(wm, show=args.show, save=args.save)


def cmd_inspect(args: argparse.Namespace) -> None:
    from .plotting import plot_country

    config = config_from(args)
    codes = resolve_codes(config, args.countries)
    wm = build(config, only=set(codes) if args.quick else None)
    for code in codes:
        res = wm.results[code]
        print(f"{code} {wm.countries[code].name}: {res.status}, {len(res.parts)} pieces, "
              f"area {res.original.area:,.1f} -> {res.cut.area:,.1f} mm², "
              f"added {res.added.area:,.2f}, removed {res.removed.area:,.2f}, "
              f"dropped {res.dropped_parts} small pieces"
              + (f" – {'; '.join(res.notes)}" if res.notes else ""))
        save = None
        if args.save:
            save = args.save / f"{code}.png" if len(codes) > 1 or args.save.suffix == "" else args.save
        plot_country(wm, code, save=save)


def cmd_download(args: argparse.Namespace) -> None:
    path = download(args.data_dir, args.resolution, force=args.force)
    print(f"{path} ({path.stat().st_size / 1e6:.1f} MB)")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="world-map",
        description="Country outlines for a CNC-cut world map.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("build", help="write the viewer site plus SVG/DXF/CSV outputs for each cutter")
    add_map_options(p, cutters=True)
    p.add_argument("--out", type=Path, default=Path("output"), help="output directory (default: ./output)")
    p.add_argument("--include-original", action="store_true",
                   help="also put the unmodified outlines in the DXFs (layer ORIGINAL)")
    p.add_argument("--keep-position", action="store_true",
                   help="keep per-country DXFs at their position on the whole map "
                        "instead of moving each to 0,0")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("view", help="show the whole map in a matplotlib window")
    add_map_options(p)
    p.add_argument("--show", choices=["cut", "original", "both"], default="cut")
    p.add_argument("--save", type=Path, help="save to an image file instead of opening a window")
    p.set_defaults(func=cmd_view)

    p = sub.add_parser("inspect", help="compare original and cut outline for countries")
    add_map_options(p)
    p.add_argument("countries", nargs="+", help="ADM0_A3 codes (e.g. FRA) or country names")
    p.add_argument("--save", type=Path,
                   help="save to an image (or a directory, for several countries) instead of a window")
    p.add_argument("--quick", action="store_true",
                   help="only process these countries and their neighbours (faster)")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("download", help="download the Natural Earth source data")
    p.add_argument("--resolution", choices=RESOLUTIONS, default="50m")
    p.add_argument("--data-dir", type=Path, default=Path("data"))
    p.add_argument("--force", action="store_true", help="download again even if cached")
    p.set_defaults(func=cmd_download)

    args = parser.parse_args(argv)
    args.func(args)
