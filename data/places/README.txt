PLACES FOR SEARCH AND MEETING SPOTS
===================================

pune_sample.csv holds SAMPLE places with APPROXIMATE coordinates, for testing only.
Names of well known places are real, but their positions can be a few hundred
metres off, and some "Example style" names (like "Baner Hilltop Cafe") are
placeholders. Replace them with real data before launching.

How to add your own places (no coding):
1. In QGIS, open your layer of places (points) and export it:
   Right click the layer > Export > Save Features As > GeoJSON (CRS: EPSG:4326).
2. Make sure the table has a "name" column and a "category" column.
   Categories the app understands:
   area, cafe, restaurant, mall, park, hill, shop, street, landmark
3. Put the file in this folder (data/places/). It is picked up the next time
   the app starts. CSV files with the same columns as pune_sample.csv work too.

Extra map layers (shown on the maps, not searched):
   Put any GeoJSON in data/layers/ (for example ward boundaries or roads).
