/* AgroTrace OWL widgets — Odoo v20 OWL 3 powers reactive form relations. */
(function () {
  "use strict";
  if (typeof owl === "undefined") return;
  const { Component, mount, xml, proxy, useProps, onMounted, onWillUnmount } = owl;

  class PlantingRelations extends Component {
    static template = xml`
      <div class="relation-info">
        <div class="relation-item">
          <span class="relation-label">Yıl</span>
          <span class="relation-value" id="auto-year" t-out="this.state.year"></span>
          <span class="relation-note">otomatik</span>
        </div>
        <div class="relation-item">
          <span class="relation-label">Dönüm</span>
          <span class="relation-value" id="auto-decare" t-out="this.state.decare"></span>
          <span class="relation-note">parselden</span>
        </div>
      </div>`;

    props = useProps([
      "parcelDecares",
      "isNew",
      "currentYear",
      "initialYear",
      "initialDecare",
    ]);

    setup() {
      const props = this.props;
      this.state = proxy({
        year:
          props.isNew || props.initialYear == null
            ? props.currentYear
            : props.initialYear,
        decare: props.initialDecare || "—",
      });

      let parcelEl = null;
      let dateEl = null;

      const onParcelChange = () => {
        const raw = props.parcelDecares[parcelEl.value];
        this.state.decare = raw === undefined || raw === "" ? "—" : raw;
      };

      const onDateChange = () => {
        const value = dateEl.value;
        this.state.year = value ? Number(value.slice(0, 4)) : props.currentYear;
      };

      onMounted(() => {
        parcelEl = document.getElementById("id_parcel");
        if (parcelEl) {
          parcelEl.addEventListener("change", onParcelChange);
          onParcelChange();
        }
        if (props.isNew) {
          dateEl = document.getElementById("id_planted_on");
          if (dateEl) {
            dateEl.addEventListener("change", onDateChange);
            dateEl.addEventListener("input", onDateChange);
            onDateChange();
          }
        }
      });

      onWillUnmount(() => {
        if (parcelEl) parcelEl.removeEventListener("change", onParcelChange);
        if (dateEl) {
          dateEl.removeEventListener("change", onDateChange);
          dateEl.removeEventListener("input", onDateChange);
        }
      });
    }
  }

  function initPlantingRelations() {
    const root = document.getElementById("planting-relations");
    const data = document.getElementById("planting-relations-props");
    if (!root || !data || root.dataset.mounted === "1") return;
    root.dataset.mounted = "1";
    const props = JSON.parse(data.textContent);
    mount(PlantingRelations, root, { props });
  }

  window.AgroTrace = { PlantingRelations, initPlantingRelations };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initPlantingRelations);
  } else {
    initPlantingRelations();
  }
})();
