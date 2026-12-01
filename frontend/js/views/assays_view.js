window.OAAssays = {
  props: ["refreshKey"],
  data() { return { rows: [], err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    running() { return this.rows.filter((r) => r.status === "running").length; },
    benchConflicts() { return this.rows.filter((r) => r.bench_lock_conflict).length; },
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.assays(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      if (row.bench_lock_conflict) return "row-bad";
      const s = row.status;
      if (s === "completed") return "row-ok";
      if (s === "running" || s === "pending") return "row-warn";
      if (s === "void") return "row-bad";
      return "";
    },
    benchText(row) {
      if (row.bench_lock_conflict) return "台位双占冲突";
      if (row.bench_occupied) return `台位占用 · ${row.bench_lock_holder || "?"}`;
      return "台位空闲";
    }
  },
  template: `
  <div class="view-assays">
    <div class="view-head">
      <h2 class="section-title">化验台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="msg err" v-if="benchConflicts">
      化验台位双占冲突 {{ benchConflicts }} 单，违反「占台修链锁」，请先停炉复核争用痕。
    </div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>sample_code</th><th>bench_name</th><th>台位锁</th><th>status</th><th>cu_pct</th><th>fe_pct</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.sample_code }}</td><td>{{ row.bench_name }}</td><td>{{ benchText(row) }}</td><td>{{ row.status }}</td><td>{{ row.cu_pct }}</td><td>{{ row.fe_pct }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 在检 {{ running }} · 台位冲突 {{ benchConflicts }} · 接口 /api/assays</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位。</p>
      <p>扣湿锁定后方可交割；交割回写后方可发运放行。</p>
    </section>
  </div>`
};
