let googleLoader;

function loadGoogle(key) {
    if (!googleLoader) {
        googleLoader = new Promise((resolve, reject) => {
            if (window.google?.maps?.importLibrary) {
                resolve(window.google.maps);
                return;
            }
            const callback = "__minorGoogleReady";
            const script = document.createElement("script");
            const timer = setTimeout(() => fail(new Error("Map load timed out")), 10000);
            function fail(error) {
                clearTimeout(timer);
                delete window[callback];
                script.remove();
                reject(error);
            }
            window[callback] = () => {
                clearTimeout(timer);
                delete window[callback];
                resolve(window.google.maps);
            };
            const query = new URLSearchParams({ key, callback, loading: "async", v: "weekly" });
            script.src = "https://maps.googleapis.com/maps/api/js?" + query;
            script.async = true;
            script.onerror = () => fail(new Error("Map script is unavailable"));
            document.head.append(script);
        }).catch(error => {
            googleLoader = undefined;
            throw error;
        });
    }
    return googleLoader;
}

function element(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
}

const position = ([lat, lng]) => ({ lat, lng });

export default function render({data, parentElement, setTriggerValue}) {
    const previous = parentElement.querySelector(".road-map");
    const host = previous.cloneNode(false);
    previous.replaceWith(host);
    const toolbar = parentElement.querySelector(".map-tools");
    const status = parentElement.querySelector(".map-status");
    toolbar.replaceChildren();
    status.textContent = data.pinMode ? data.instructions : data.placement ? "Click the map to use that point as the disruption centre." : "";
    let disposed = false;
    let viewer;
    let tileFailed = false;
    const visibility = new Map();
    for (const group of ["Baseline", "Recommended", "Alternatives", "Charging detour", "Disruption"]) {
        if (!data.lines.some(line => line.group === group) && !(group === "Disruption" && data.events.length)) continue;
        const label = element("label");
        const checkbox = element("input");
        const dot = element("span", "●");
        dot.style.color = {Baseline:"#2979e8", Recommended:"#10ac71", Alternatives:"#e49621",
            "Charging detour":"#9660f4", Disruption:"#e84756"}[group];
        checkbox.type = "checkbox";
        checkbox.checked = true;
        label.append(checkbox, dot, document.createTextNode(group));
        toolbar.append(label);
        checkbox.addEventListener("change", () => {
            visibility.set(group, checkbox.checked);
            viewer?.toggle(group, checkbox.checked);
        });
    }

    function button(name, action) {
        const control = element("button", name);
        control.type = "button";
        control.addEventListener("click", action);
        toolbar.append(control);
    }
    button("Fit to route", () => viewer?.fit(data.fit));
    button("Full screen", () => {
        if (document.fullscreenElement) document.exitFullscreen();
        else host.requestFullscreen?.().catch(() => { status.textContent = "Full screen is unavailable in this browser."; });
    });

    if (data.places.length) {
        const form = element("form");
        const search = element("input");
        const button = element("button", "Find");
        search.type = "search";
        search.placeholder = "Road or landmark";
        search.setAttribute("aria-label", "Find a road or landmark");
        const suggestions = element("datalist");
        suggestions.id = "minor-places-" + Math.random().toString(36).slice(2);
        search.setAttribute("list", suggestions.id);
        for (const place of data.places) {
            const option = element("option");
            option.value = place.name;
            suggestions.append(option);
        }
        form.append(search, suggestions, button);
        form.addEventListener("submit", event => {
            event.preventDefault();
            const needle = search.value.trim().toLowerCase();
            if (!needle) return;
            const match = data.places.find(place => place.name.toLowerCase().includes(needle));
            if (match) viewer?.pan(match.point);
            status.textContent = match ? match.name : "No matching road or landmark in the loaded network.";
        });
        toolbar.append(form);
    }

    function pick(lat, lng, action = data.pinMode) {
        if (data.pinMode && action !== "explore") setTriggerValue("point", [lat, lng, action]);
        else if (data.placement) setTriggerValue("point", [lat, lng]);
    }

    function leaflet(withTiles, fallback) {
        host.replaceChildren();
        const map = L.map(host, {minZoom: 2, maxZoom: 20, scrollWheelZoom: false})
            .setView(data.origin, data.zoom ?? 14);
        const routes = new Map();
        function layer(group) {
            if (!routes.has(group)) routes.set(group, L.layerGroup().addTo(map));
            return routes.get(group);
        }
        if (withTiles) {
            const attribution = '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a> contributors';
            L.tileLayer(data.tileUrl, {maxNativeZoom: 19, attribution: attribution}).on("tileerror", () => {
                if (tileFailed) return;
                tileFailed = true;
                status.textContent = "Map tiles unavailable. The local road network and routes remain visible.";
            }).addTo(map);
        }
        for (const event of data.events) L.circle(event.point, {
            radius: event.radius, color: "#db4650", weight: 1, fillOpacity: .17, interactive: false
        }).addTo(layer("Disruption"));
        for (const line of data.lines) L.polyline(line.path, {
            color: line.color, weight: line.width, opacity: line.group === "Network" ? .45 : .95,
            interactive: false
        }).addTo(layer(line.group));
        for (const marker of data.markers) {
            if (marker.role) {
                const pin = element("span", marker.name[0]);
                pin.className = "journey-pin";
                pin.style.backgroundColor = marker.color;
                L.marker(marker.point, {draggable: true, alt: marker.name,
                    icon: L.divIcon({html: pin, className: "journey-pin-container", iconSize: [23, 23]})})
                    .on("dragend", e => {const p = e.target.getLatLng(); pick(p.lat, p.lng, marker.role);})
                    .bindTooltip(element("span", marker.name)).addTo(map);
            } else {
                L.circleMarker(marker.point, {radius: 6, fillColor: marker.color, color: "#fff",
                    fillOpacity: 1, weight: 2}).bindTooltip(element("span", marker.name)).addTo(map);
            }
        }
        map.on("click", event => pick(event.latlng.lat, event.latlng.lng));
        const resize = new ResizeObserver(() => map.invalidateSize());
        resize.observe(host);
        function fit(points) {
            if (points.length) map.fitBounds(L.latLngBounds(points), {padding: [24, 24], maxZoom: points.length === 1 ? 10 : 16});
        }
        if (fallback) status.textContent = fallback;
        fit(data.fit);
        return {
            fit, pan: point => map.setView(point, Math.max(map.getZoom(), 16)),
            toggle(group, visible) {
                const groupLayer = routes.get(group);
                if (groupLayer) visible ? groupLayer.addTo(map) : map.removeLayer(groupLayer);
            },
            destroy() { resize.disconnect(); map.remove(); }
        };
    }

    async function googleMap() {
        const oldAuth = window.gm_authFailure;
        let timedOut;
        let idleListener;
        let current;
        let fail;
        const authentication = new Promise((_, reject) => { fail = reject; });
        const auth = () => fail(new Error("Google Maps credentials were rejected"));
        window.gm_authFailure = auth;
        try {
            const maps = await Promise.race([loadGoogle(data.googleKey), authentication]);
            const [{Map: GoogleMap, Polyline, Circle}, {AdvancedMarkerElement, PinElement}] =
                await Promise.race([Promise.all([maps.importLibrary("maps"), maps.importLibrary("marker")]), authentication]);
            if (disposed) return;
            const map = new GoogleMap(host, {
                center: position(data.origin), zoom: data.zoom ?? 14, mapId: "DEMO_MAP_ID",
                mapTypeId: data.provider === "Google Satellite" ? "satellite" :
                    data.provider === "Google Hybrid" ? "hybrid" : "roadmap",
                mapTypeControl: true, fullscreenControl: false, streetViewControl: false,
                gestureHandling: "cooperative"
            });
            const overlays = new Map();
            function group(name, shape) {
                if (!overlays.has(name)) overlays.set(name, []);
                overlays.get(name).push(shape);
            }
            for (const event of data.events) group("Disruption", new Circle({
                map, center: position(event.point), radius: event.radius, fillColor: "#db4650",
                strokeColor: "#db4650", strokeWeight: 1, fillOpacity: .17, clickable: false
            }));
            const lines = data.reference ? [{
                group: "Google reference", path: data.reference.geometry, color: "#2979e8", width: 6
            }] : data.lines;
            for (const line of lines) group(line.group, new Polyline({
                map, path: line.path.map(position), strokeColor: line.color, strokeWeight: line.width,
                strokeOpacity: line.group === "Network" ? .4 : .95, clickable: false
            }));
            const markers = data.reference ? [
                {name: "Origin", point: data.origin, color: "#1686de"},
                {name: "Destination", point: data.destination, color: "#172d42"}
            ] : data.markers;
            for (const marker of markers) {
                const pin = new PinElement({background: marker.color, borderColor: "#fff", glyphColor: "#fff"});
                const advanced = new AdvancedMarkerElement({map, position: position(marker.point), title: marker.name,
                    content: pin.element, gmpDraggable: Boolean(marker.role)});
                if (marker.role) advanced.addListener("dragend", event => {
                    if (event.latLng) pick(event.latLng.lat(), event.latLng.lng(), marker.role);
                });
                group("Markers", advanced);
            }
            const click = map.addListener("click", event => {
                if (event.latLng) pick(event.latLng.lat(), event.latLng.lng());
            });
            const bounds = points => {
                const rectangle = new maps.LatLngBounds();
                for (const point of points) rectangle.extend(position(point));
                return rectangle;
            };
            current = {
                fit(points) { if (points.length) map.fitBounds(bounds(points), 30); },
                pan(point) { map.panTo(position(point)); map.setZoom(16); },
                toggle(name, visible) {
                    for (const item of overlays.get(name) || []) item.setMap(visible ? map : null);
                },
                destroy() {
                    click.remove();
                    for (const items of overlays.values()) for (const item of items) {
                        if (item.setMap) item.setMap(null);
                        else item.map = null;
                    }
                }
            };
            const ready = new Promise((resolve, reject) => {
                idleListener = maps.event.addListenerOnce(map, "tilesloaded", resolve);
                timedOut = setTimeout(() => reject(new Error("Google Maps tiles were unavailable")), 10000);
            });
            current.fit(data.fit);
            await Promise.race([ready, authentication]);
            if (disposed) current.destroy();
            else if (data.reference) status.textContent = data.reference.distance.toFixed(2) + " km · " + data.reference.minutes.toFixed(1) + " min";
            return disposed ? undefined : current;
        } catch {
            current?.destroy();
            if (disposed) return;
            host.replaceChildren();
            if (data.reference) status.textContent = "The Google reference map is unavailable.";
            else return leaflet(true, "Google Maps unavailable. Showing the OpenStreetMap interface.");
        } finally {
            clearTimeout(timedOut);
            idleListener?.remove();
            if (window.gm_authFailure === auth) window.gm_authFailure = oldAuth;
        }
    }

    if (data.googleKey && data.provider.startsWith("Google")) {
        googleMap().then(map => {
            if (disposed) return;
            viewer = map;
            for (const [group, visible] of visibility) viewer?.toggle(group, visible);
        });
    } else viewer = leaflet(data.provider === "OpenStreetMap");

    return () => {
        disposed = true;
        viewer?.destroy();
    };
}

