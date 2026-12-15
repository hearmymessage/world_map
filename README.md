# World Map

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