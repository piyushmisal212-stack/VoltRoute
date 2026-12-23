# Data and dependency notices

- Central Pune road data and OSRM route input © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), Open Database License (ODbL). The filtered bundled export is in `data/pune-osm.json`. The bundled illustrative networks are separate.
- The default OSRM endpoint is provided by [FOSSGIS](https://routing.openstreetmap.de/about.html). Photon place search uses [OpenStreetMap via komoot](https://github.com/komoot/photon). OpenStreetMap tiles follow the [tile usage policy](https://operations.osmfoundation.org/policies/tiles/).
- [Leaflet 1.9.4](https://leafletjs.com/) is distributed under the BSD 2-Clause licence. See `components/vendor/Leaflet-LICENSE` in the source or portable application's `_internal` directory.
- The portable build bundles Python, Streamlit, NetworkX, NumPy, Pandas, SciPy, Plotly, Requests, PyDeck, Altair and their dependencies. Bundled packages retain their distribution metadata and licence notices where supplied by their wheels.
- Google Maps and Routes are optional services. Google-provided map and route content is used with provider attribution and is excluded from project data and offline exports. [Google terms](https://www.google.com/help/terms_maps/) · [Google privacy policy](https://policies.google.com/privacy).

