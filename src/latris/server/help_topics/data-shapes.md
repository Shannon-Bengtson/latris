---
title: Shapes
summary: Register regions, lines or points (a GeoPackage, GeoJSON, GeoParquet or a zipped shapefile), run steps on them with geopandas, and see what each step did to them.
place: data
---

## What shapes are

Shapes are things with an outline or a position: catchments, council areas, rivers, monitoring sites. Each one is a feature: a geometry (a polygon, a line, a point) and a row of attributes (its name, its population). Latris reads a set of shapes from a GeoPackage, a GeoJSON file, a GeoParquet file or a shapefile, and hands them to your steps as a `geopandas` `GeoDataFrame`.

Shapes need a few more libraries than tables: `pip install "latris[geo]"`.

## Registering shapes

`latris data add regions.gpkg` puts the bytes in the project's data store, outside git, and commits the registration, as for a table. For shapes the registration says what the file holds: how many features and of which geometry types, the coordinate system, the extent (the box around everything, in the file's own coordinates), and the attribute columns with their types.

A shapefile is several files (`.shp`, `.shx`, `.dbf` and usually `.prj`). Put them in one `.zip` and register that. A file holds one set of shapes: a GeoPackage with several layers is refused, naming them, so save the layer you mean as a file of its own.

What the file doesn't say is listed, never guessed. The one that matters most is the coordinate system: a shapefile with no `.prj` doesn't say what its coordinates mean, and `latris data add` prints that as "not found". `latris data show <name>` shows it again.

## Coordinate systems: nothing is converted for you

A coordinate system says what the numbers in a geometry mean: degrees of longitude and latitude, or metres on some map projection. Two layers in different systems don't line up, even when they show the same place.

Latris never converts one into another. Shapes reach your step in the system their file gives, are stored in the system your step returns them in, and are described and drawn in it. The one exception is a map preview, which reprojects the copy it draws into latitude and longitude and says so. If a step needs another system, it converts in its own code (`regions.to_crs("EPSG:3577")`), where you can see it and review it, and the view of that step then says the coordinate system changed. A template that combines shapes with a grid refuses when the two are in different systems and names both, so a mismatch is something you are told, not something quietly worked around.

## Across the antimeridian

Places that straddle 180° of longitude (Fiji, the Aleutians, Chukotka) have features on both sides of the line. Latris gives such a layer an extent taken across the line, a box a few degrees wide whose west is greater than its east, and says it crosses. It doesn't move or wrap any coordinate. A map preview, which is only for drawing, cuts such an outline at the line so that it draws as two parts on either edge of the map.

A single outline drawn across the line and not cut there looks, to any program, like one that runs the long way round the world. GeoJSON asks for such outlines to be cut at the line. Where one isn't, Latris reads it as written and lists it as "not found", since it can't tell which was meant.

## Steps on shapes

A step that reads shapes is handed a `GeoDataFrame`, its own copy to change. A step that returns a `GeoDataFrame` has made shapes; one that returns an ordinary table has made a table, which is how shapes reach an analysis: analyses read tables.

```python
def populated(regions, *, least=1):
    """The regions with at least ``least`` people."""
    return regions[regions["population"] >= least]
```

Latris stores the shapes a step made as GeoParquet, and records how many features there are, their geometry types, the coordinate system, the extent and each attribute's statistics. The built-in checks hold a table to something and don't apply to shapes; a check you write as a function is handed the `GeoDataFrame`.

On a layer in longitude and latitude, an area, a length, a distance, a centroid or a buffer comes out in degrees, which is rarely what anyone wants, and geopandas warns when a step asks for one. Convert to a system in metres first, in the step (`regions.to_crs(...)`), and there is no warning. Run with the `latris` command, the warning is printed and the step still runs. Run from a program of your own that calls Latris (a script, a test), the step is stopped instead, with a message naming that program's file: to word its warning geopandas reads the files of the code that is running, and a step may read only what it is handed.

## Fingerprints

The fingerprint of a set of shapes is worked out from its coordinate system, each feature's geometry and the attributes, in feature order. It is of what the file holds, not of the file: the same features, with the same coordinates and the same attributes, have one fingerprint however the file was written. A format can change what is held, though. GeoJSON keeps a whole-number column at the width its values need where a GeoPackage keeps it at full width, and a shapefile shortens column names and keeps no time of day, so the same layer saved in two formats can have two fingerprints. Any change gives another: a point moved, a feature added, the features in another order, an outline started from another corner, another coordinate system.

## Seeing what a step did

`latris data shapes <recipe> <step>` shows the shapes a step made the last time it ran successfully:

- the layer: how many features, by geometry type, the coordinate system and the extent;
- the attributes, as `latris data view` shows a table: each column's statistics over every feature, and a few rows;
- a drawing: the outlines of the first features, simplified so a screen can hold them, and labelled as simplified. The command line says what the drawing holds; `--json` gives the outlines, which an app draws as a map. A drawing is for looking at, never for measuring;
- what changed, when the step reads one set of shapes and Latris can tell which feature is which: features added and removed, features whose geometry changed, and what changed in their attributes.

Latris tells which feature is which by the step's key (`--key` on `latris data step add`), or else by a column named `id` that both the input and the output have, with a different value for every feature. Without either, the input and the output are shown side by side and it isn't called a change.

Whether a geometry changed is worked out from the stored shapes, not from the drawing, so a point that moved by a millimetre counts. Every count and statistic is over every feature; only the rows shown and the drawing are cut down for the screen, and they say so. `--drawn` sets how many features are drawn, `--sample` how many rows are shown and `--listed` how many changes are listed.

## A map preview

`latris data map <recipe> <step>` gives a map preview of a step's shapes, in the same format as a grid's (see the Gridded Data topic): the first `--features` features (2000 unless you say) as GeoJSON, outlines simplified and labelled so, each with its attributes. `--value <column>` names a numeric column to colour the features by: its values come with their range and a suggested scale. The colours are the app's. Shapes in another coordinate system are reprojected into latitude and longitude for the preview alone, and it says so; a feature lying wholly east of 180° comes out from -180 to 180, and one across the antimeridian is cut there. Past the cap (5000 features, about a megabyte) the outlines are simplified further, and then the last features left out, and it says so.

A shapes dataset has the same preview before any step has read it: `latris data map-dataset <dataset>`, with the same options. It reads the file as it was registered and runs nothing.

## What isn't here

Latris doesn't edit geometry, convert between coordinate systems or draw a styled map: converting is a step you write, and the map is the app's. Satellite and other raster images aren't shapes. A draft step that makes shapes (`latris data step try`) shows its layer and attributes, not the full view.
