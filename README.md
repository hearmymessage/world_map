# World Map

**Live viewer:** https://hearmymessage.github.io/world_map/

We are aiming to produce a set of country outline vectors for countries in the world.

The features we need are:
- Map projection: Natural Earth (maybe Equal Earth as an alternative)
- Suggested colours: a limited palette of perhaps 5 colours will be available. Suggest colour usage to provide good contrast between neighbouring countries i.e. minimise two bordering countries which have the same colour assignment
- The outlines will be used to cut shapes on a CNC router using a 6.35mm cutter - inner corner radii of less than 6.35 / 2 cannot be cut. If this looks bad, a smaller 3.675mm cutter can be used but this is not preferred.
- Scale: the whole world map should measure 2.5m wide but this should be adjustable

## Source Data

Natural Earth provides a large variety of data. This set in particular seems a good starting point: 
- [Documentation](https://www.naturalearthdata.com/downloads/110m-cultural-vectors/110m-admin-0-countries/)
- [Data](https://github.com/nvkelso/natural-earth-vector/tree/master/110m_cultural)

Research other data sources as well and suggest a source. 

## Code

Use Python with uv. Provide a way to view the whole world map data as well as a way to inspect individual country outlines before and after modification for cut outline.

## Output

Vector images.
Whole world map in SVG and DXF.
Individual countries as individual DXF files.

---

# Implementation

## Quick start

```bash
uv sync                      # install dependencies (Python 3.14)
uv run world-map build       # download data (first run), process both cutters, write everything to ./output
```

Then open `output/index.html` in a browser, straight from disk or served by any web server.

| Command | What it does |
| --- | --- |
| `uv run world-map build [--cutters 6.35,3.175]` | Writes the viewer site and, for each cutter, the SVG/DXF/CSV outputs (see below) |
| `uv run world-map view [--show cut\|original\|both] [--save map.png]` | Whole map in a matplotlib window |
| `uv run world-map inspect FRA "New Zealand" [--save dir/] [--quick]` | Before/after comparison for one or more countries (code or name) |
| `uv run world-map download [--resolution 10m]` | Fetch source data only |

Options shared by all commands (`uv run world-map build --help`). `build` takes `--cutters` (a list, the first
being the viewer's default) instead of `--tool-diameter`:

| Option | Default | |
| --- | --- | --- |
| `--width MM` | 2500 | Width of the whole map (projection frame, i.e. ±180° at the equator) |
| `--projection` | `natural-earth` | Also `equal-earth`, `natural-earth-2`, `robinson` |
| `--tool-diameter MM` | 6.35 | Cutter diameter; try `3.175` for the 1/8" cutter |
| `--min-area MM2` | 8 | Pieces smaller than this are dropped (~3 mm dot) |
| `--palette` | 5 colours | Comma-separated hex colours; the count sets the number of colours |
| `--near MM` | 3 | Countries this close across water also get different colours |
| `--exclude CODES` | | e.g. `--exclude ATA` to leave out Antarctica |
| `--resolution` | `50m` | Natural Earth `10m`, `50m` or `110m` |

`build` also takes `--include-original` (adds the unmodified outlines to the DXFs on a separate layer)
and `--keep-position` (per-country DXFs keep their place on the world sheet instead of starting at 0,0).

Run the tests with `uv run pytest`.

## Outputs

`build` writes a static site to `output/`:

```
output/
  index.html                  the viewer
  data/base.js                original outlines + frame (shared)
  data/cutter-6.35.js         cut outlines, colours, stats for each cutter (loaded on demand)
  cutter-6.35mm/              downloads for each cutter:
    world_map.svg  world_map.dxf  countries.csv  countries.zip  countries/<CODE>_<Name>.dxf
  cutter-3.175mm/  ...
```

All coordinates are in millimetres; the world sheet has its origin at the lower-left corner of the projection frame.
Colours are kept the same across cutters wherever possible, so switching cutters only recolours countries that must change.

- **`world_map.svg`**: Inkscape-style layers: frame, cut outlines filled with their suggested colour, original outlines (hidden), labels.
- **`world_map.dxf`**: one layer per colour (`CUT_COLOUR_1` … `CUT_COLOUR_5`, with the colour set on the layer), so each colour's sheet can be cut separately; `FRAME` (map outline) and `LABELS` (country codes) are on their own layers so they can be ignored in CAM.
- **`countries/<CODE>_<Name>.dxf`**: one per country, layer `CUT`, moved to 0,0. Each closed polyline is one physical piece (islands are separate pieces; holes for enclaves are inner polylines).
- **`countries.csv`**: per country: status, colour, number of pieces, size, position on the world sheet, area added/removed, gap left, dropped islands, notes.
- **`countries.zip`**: all the per-country DXFs in one download.
- **`index.html`** (viewer):
  - switch between cutters;
  - pan and zoom the whole map (mouse, or pinch on touch screens), and toggle original outlines, cut outlines and changes;
  - search, or click a country to see its original and cut outlines with the cutter drawn to scale;
  - drag the divider to resize the side panel (double-click it to reset; the width is remembered);
  - share a link to a view, e.g. `index.html#cutter=3.175&c=CHE`.

Country codes are Natural Earth `ADM0_A3` (≈ ISO 3166 alpha-3, but always present: `ISO_A3` is `-99` for e.g. France and Norway).

## Publishing the viewer

The site is static with relative paths, so it works from disk, from any web server, and under a sub-path.

**GitHub Pages:** `.github/workflows/pages.yml` tests, builds and deploys on every push to `main`.
One-off setup on GitHub: **Settings → Pages → Source: GitHub Actions**. The site is then at
https://hearmymessage.github.io/world_map/. It deploys from a build artifact, not a `gh-pages` branch, because a Forgejo push
mirror deletes branches that only exist on GitHub.

**Forgejo:** `.forgejo/workflows/pages.yml` runs the same test and build on Forgejo Actions and keeps the site as a
downloadable artifact. Forgejo has no built-in Pages. To serve the site from Forgejo as well, run a pages server that
serves a branch (e.g. Codeberg's pages-server or git-pages) and set the repository variable `PAGES_BRANCH`
(e.g. `pages`). The workflow then force-pushes the site to that branch as a single commit.

While `.forgejo/workflows/` exists, Forgejo ignores `.github/workflows/`, so the two don't both run on Forgejo.

**Push mirror to GitHub:** GitHub only accepts pushes that add or change files in `.github/workflows/` when the token
is allowed to modify workflows. A classic token needs the `workflow` scope; a fine-grained token needs
**Workflows: Read and write**. Without it, the mirror push of these files is rejected. Pushes arriving through the
mirror trigger the GitHub workflow like any other push.

## Scale

At 2500 mm wide the map is about **1:14,000,000**, so 1 mm ≈ 14 km and the 6.35 mm cutter is ≈ 89 km wide.
This decides a lot: any feature narrower than ~89 km can't be cut between two neighbouring pieces.

## How the cut outlines are made

A round cutter can't make an inside corner tighter than its radius *r*. What it actually produces is the morphological
*closing* of the shape (`buffer(r).buffer(-r)`). Pieces also have to fit their neighbours. So every **land border**
must be smooth to radius *r* on *both* sides, and both neighbours must use the *same* curve. Otherwise they overlap
or leave gaps. **Coastlines** are cut from one side only, so peninsulas and islands keep their convex detail.

Countries are processed smallest first (see `src/world_map/cutting.py`):

1. **Open** the country (`buffer(-r).buffer(r)`) against countries not yet processed, treating sea as free space.
   This rounds convex corners along land borders and gives up slivers narrower than the cutter.
2. **Close** each piece so its inside corners can be cut, without entering finished pieces. Drop pieces under `--min-area`.
3. Land given up is claimable by later (larger) neighbours, so their border follows this one exactly.
4. Land nobody could keep is merged into the neighbouring piece with the longest shared edge. This happens where a
   large country's spike is narrower than the cutter, e.g. South Africa's north-western tip between Namibia and Botswana.
5. A final pass fixes any remaining tight inside corner (usually where a border meets the coast or at a merged gap).
   The piece gets the rounded fill the cutter would leave anyway, and the neighbour is trimmed by the same convex arc.
6. Every piece is checked with the cutter model. With the defaults, pieces don't overlap (only ~1 µm numerical slivers).
   The only uncuttable remainder is 0.08 mm² on Eswatini, which is reported by `build` and in the CSV.

What to expect with the 6.35 mm cutter:

- **Small countries** keep their position but become rounded blobs (Belgium, Switzerland). Wiggly borders become smooth curves.
- **67 countries are omitted**: microstates, small island nations whose islands are all under the minimum area, and
  places narrower than the cutter along their land borders (e.g. Luxembourg, Gambia, Brunei, Palestine/West Bank).
  Where neighbours' pieces now cover an omitted country's land, `build` prints it and it is recorded in the CSV notes,
  e.g. `PSX ... covered by: ISR 99%`, `GMB ... SEN 100%`. **Check these.** Absorbing a disputed or sensitive
  territory into a neighbour can read as a political statement. Options are engraving or marking it, using the smaller
  cutter, or adjusting by hand.
- **Small gaps** remain along about 2% of border length, mostly at three-country junctions where a sliver narrower than
  the cutter belongs to no piece. The `gap_area_mm2` column in the CSV and the blue areas in the inspector show them.
- The 3.175 mm cutter keeps far more detail: Palestine, Gambia and Brunei survive, and borders are much less smoothed.
  Compare in the viewer, or with `uv run world-map inspect CHE --tool-diameter 3.175`.

## Colours

The colour assignment is a graph colouring. Countries sharing a land border must differ (hard constraint). Countries within
`--near` mm across water should differ where possible (e.g. UK/France). It uses a DSatur start followed by a local search
that also balances how often each colour is used. With 5 colours the current map has no clashes and 35 countries per colour.
Change the palette with `--palette "#hex,#hex,..."`. Fewer colours also work (4 suffices for any planar map, though exclaves can break that).

## Source data

The default is **Natural Earth 1:50m Admin 0 – Countries** (public domain), downloaded as GeoJSON from the
`nvkelso/natural-earth-vector` repository. Reasons:

- At about 1:14M, 1:50m data already has more detail than a 6.35 mm cutter can reproduce. 1:110m (the dataset linked above) is
  visibly coarse at 2.5 m wide; 1:10m is available with `--resolution 10m` but adds nothing after cutter compensation.
- Borders are topologically consistent (neighbours share vertices), which the cutting step relies on.
- Public domain: no attribution or non-commercial restrictions on a physical product.
- Natural Earth also publishes "point of view" variants for disputed borders, if a particular country's view is wanted.

Alternatives considered (worth checking licences before a commercial use):

| Source | Notes |
| --- | --- |
| geoBoundaries (CGAZ ADM0) | Open (CC BY 4.0), more detailed, composite with a defined disputed-areas policy |
| World Bank Official Boundaries | CC BY 4.0, follows World Bank / UN boundary conventions; useful if an "official" stance on disputed areas matters |
| Eurostat GISCO countries | 1:1M–1:60M generalisations; licence terms restrict some commercial uses |
| GADM | Very detailed, but free for non-commercial use only |
| OpenStreetMap | Most detailed (ODbL), but needs heavy generalisation and share-alike attribution |

At this scale, detail beyond Natural Earth 50m disappears under the cutter. So the source choice matters mainly for
**which disputed borders are shown and how**, not for accuracy.

## Fixing and hardware

### Wallplates

Continents with multiple countries in the same landmass will be mounted to a wallplate. Each country piece will be machine with two holes on the reverse to fit either a wooden dowel or the head of a DIN 927 headless shoulder screw e.g. https://www.accu.co.uk/search?cs_ids=1503&query=din927 , plus a hole for a magnet.

The wallplate will be ~3mm plywood.
