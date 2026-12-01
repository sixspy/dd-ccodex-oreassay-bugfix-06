window.OALabs = {
  props: ["refreshKey"],
  data() { return { rows: [], err: "", loading: false, filter: "", note: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    conflicts() { return this.rows.filter((r) => r.lock_conflict).length; },
    drift() { return this.rows.filter((r) => !r.ledger_sync).length; },
    occupied() { return this.rows.filter((r) => r.occupied).length; },
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.labs(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      if (row.lock_conflict || !row.ledger_sync) return "row-bad";
      if (row.occupied) return "row-warn";
      return "row-ok";
    },
    stateText(row) {
      if (row.lock_conflict) return "双占冲突";
      if (!row.ledger_sync) return "账实漂移";
      if (row.occupied) return `占用 · ${row.lock_holder || "?"}`;
      return "空闲";
    },
    async acquire(row) {
      this.note = "";
      try { await OAApi.acquireLab(row.id); await this.load(); }
      catch (e) { this.note = `占台被拒：${e.message}`; await this.load(); }
    },
    async release(row) {
      this.note = "";
      try { await OAApi.releaseLab(row.id); await this.load(); }
      catch (e) { this.note = `释放被拒：${e.message}`; await this.load(); }
    }
  },
  template: `
  <div class="view-labs">
    <div class="view-head">
      <h2 class="section-title">化验台台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="msg err" v-if="conflicts || drift">
      占台锁告警：双占冲突 {{ conflicts }} 台 · 账实漂移 {{ drift }} 台，请先复核「占台修链锁」争用痕。
    </div>
    <div class="msg ok" v-if="note">{{ note }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>name</th><th>location</th><th>status</th><th>占台锁</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.name }}</td><td>{{ row.location }}</td><td>{{ row.status }}</td>
            <td>{{ stateText(row) }}</td>
            <td>
              <button type="button" class="btn ghost" v-if="!row.occupied" @click="acquire(row)">占台</button>
              <button type="button" class="btn ghost" v-else @click="release(row)">释放</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 占用 {{ occupied }} · 冲突 {{ conflicts }} · 漂移 {{ drift }} · 接口 /api/labs</p>
    </div>
    <section class="panel help">
      <h3>业务提示</h3>
      <p>矿批取样后须先封样冻结，才能出具正式品位证并回写交割吨位。</p>
      <p>扣湿锁定后方可交割；交割回写后方可发运放行。</p>
      <p>占台须先过硬互斥锁；争用败方不刷绿、不写正式占台区，争用痕可在审计复核。</p>
    </section>
  </div>`
};
