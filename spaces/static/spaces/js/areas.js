/* Administrative areas. Handles the optional boundary overlay. The counts per area are on the About page (about.js). */
import {fetchJson} from "./api.js";
import {showWarning} from "./status.js";

export async function loadAreaBoundaries(map, url) {
    let collection;
    try {
        collection = await fetchJson(url);
    } catch (error) {
        console.error(error);
        showWarning("Area boundaries could not be loaded; study spaces are unaffected.");
        return;
    }
    if (collection.features.length === 0) {
        return; // No areas are imported, so there is no overlay to offer.
    }

    // L.geoJSON reads GeoJSON's [longitude, latitude] order itself.
    const boundaries = L.geoJSON(collection, {
        attribution: 'Boundaries: <a href="https://data.smartdublin.ie/dataset/administrative-areas-dcc">Dublin City Council</a> (CC BY)',
        style: {color: "#7a6a8f", weight: 2, dashArray: "6 4", fill: false},
        onEachFeature: (feature, layer) => {
            const name = document.createElement("span");
            name.textContent = feature.properties.name;
            layer.bindTooltip(name, {sticky: true});
        },
    });
    // Off by default. The layer control in the top-right corner turns it on and off.
    L.control.layers(null, {"Area boundaries": boundaries}).addTo(map);
}
