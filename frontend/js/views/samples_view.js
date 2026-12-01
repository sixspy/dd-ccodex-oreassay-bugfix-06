window.OASamples = {
  props: ["refreshKey"],
  data() { return { rows: [], err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    sealed() { return this.rows.filter((r) => r.status === "sealed").length; },
    draftGap() { return this.rows.filter((r) => r.status === "draft").length; },
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.samples(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      const s = row.status;
      if (s === "sealed") return "row-ok";
      if (s === "draft") return "row-warn";
      if (s === "rejected" || s === "voided") return "row-bad";
      return "";
    },
    sealText(row) {
      if (row.status === "sealed") return row.sealed_by ? `已封 · ${row.sealed_by}` : "已封样";
      if (row.status === "draft") return "未封样（正式证零增）";
      return row.status;
    }
  },
  template: `
  <div class="view-samples">
    <div class="view-head">
      <h2 class="section-title">封样台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="msg err" v-if="draftGap">
      待封样 {{ draftGap }} 样：未封样期间正式品位证与交割吨位零增，不得按齐套放行。
    </div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>lot_code</th><th>status</th><th>封样态</th><th>weight_kg</th><th>sealed_at</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.lot_code }}</td><td>{{ row.status }}</td>
            <td>{{ sealText(row) }}</td><td>{{ row.weight_kg }}</td><td>{{ row.sealed_at }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 已封 {{ sealed }} · 待封 {{ draftGap }} · 接口 /api/samples</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位。</p>
      <p>扣湿锁定后方可交割；交割回写后方可发运放行。</p>
    </section>
  </div>`
};
