window.OADashboard = {
  props: ["refreshKey"],
  data() { return { d: null, err: "" }; },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      try { this.d = await OAApi.dashboard(); this.err = ""; }
      catch (e) { this.err = e.message; }
    }
  },
  computed: {
    lockTampered() {
      return this.d && (this.d.lab_bench_conflicts > 0 || this.d.lab_ledger_drift > 0);
    },
    problemBenches() {
      if (!this.d || !this.d.lab_bench_snapshot) return [];
      return this.d.lab_bench_snapshot.filter((b) => b.lock_conflict || !b.ledger_sync);
    },
    statMap() {
      if (!this.d) return {};
      const d = this.d;
      return {
        "矿山": d.mines,
        "矿批": d.ore_lots,
        "已封样": d.samples_sealed,
        "待封样": d.samples_draft,
        "正式证": d.official_grade_certs,
        "扣湿锁定": d.moisture_locked,
        "交割回写": d.settle_posted,
        "发运放行": d.ship_released,
        "在检批次": d.assay_running,
        "开放退样": d.open_rejects,
        "化验台": d.lab_benches,
        "占台中": d.lab_bench_occupied,
      };
    },
    lockMap() {
      if (!this.d) return {};
      return {
        "占台中": this.d.lab_bench_occupied,
        "双占冲突": this.d.lab_bench_conflicts,
        "账实漂移": this.d.lab_ledger_drift,
        "争用拒锁": this.d.lab_lock_denied,
      };
    },
  },
  template: `
  <div class="view-dashboard">
    <h2 class="section-title">化验交割总览</h2>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="msg err" v-if="lockTampered">
      占台锁告警：双占冲突 {{ d.lab_bench_conflicts }} 台 · 账实漂移 {{ d.lab_ledger_drift }} 台。不得按齐套放行，请先复核「占台修链锁」争用痕并回滚。
    </div>
    <div class="grid-cards" v-if="d">
      <div class="stat" v-for="(v,k) in statMap" :key="k"><div class="k">{{ k }}</div><div class="v">{{ v }}</div></div>
    </div>
    <div class="panel" v-if="d">
      <h3>占台锁对账</h3>
      <div class="grid-cards">
        <div class="stat" v-for="(v,k) in lockMap" :key="k"><div class="k">{{ k }}</div><div class="v">{{ v }}</div></div>
      </div>
      <table class="data-table" v-if="problemBenches.length">
        <thead><tr><th>code</th><th>台账状态</th><th>持锁人</th><th>冲突</th><th>账实</th></tr></thead>
        <tbody>
          <tr v-for="b in problemBenches" :key="b.id" class="row-bad">
            <td>{{ b.code }}</td><td>{{ b.status }}</td><td>{{ b.lock_holder || '—' }}</td>
            <td>{{ b.lock_conflict ? '双占' : '—' }}</td>
            <td>{{ b.ledger_sync ? '同步' : '漂移' }}</td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-else-if="d.lab_bench_occupied">占台中 {{ d.lab_bench_occupied }} 台，锁态与台账一致，无冲突。</p>
      <h3>业务骨架</h3>
      <p>{{ d.skeleton }}</p>
      <h3>H3 备择写路径</h3>
      <ul><li v-for="(h,i) in d.h3_candidates" :key="i">{{ h }}</li></ul>
      <h3>矿批状态分布</h3>
      <div class="grid-cards">
        <div class="stat" v-for="(v,k) in d.lots_by_status" :key="k">
          <div class="k">{{ k }}</div><div class="v">{{ v }}</div>
        </div>
      </div>
    </div>
  </div>`,
};
