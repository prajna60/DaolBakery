// 실시간 연결: /ws 메시지를 받아 화면 값(data-live)과 상태 점을 갱신하고, 조각 화면은 htmx로 다시 읽는다.
(function () {
  let delay = 1000;
  let audio = null;

  function beep() {
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      const osc = audio.createOscillator();
      osc.frequency.value = 880;
      osc.connect(audio.destination);
      osc.start();
      osc.stop(audio.currentTime + 0.25);
    } catch (e) { /* 소리가 막혀 있어도 무시 */ }
  }

  function setDevice(name, connected) {
    document.querySelectorAll('[data-device="' + name + '"], [data-device-dot="' + name + '"]').forEach(function (el) {
      el.classList.toggle('on', !!connected);
      el.classList.toggle('off', !connected);
    });
    document.querySelectorAll('[data-device-text="' + name + '"]').forEach(function (el) {
      el.textContent = connected ? '연결됨' : '연결 끊김';
    });
  }

  function setLive(key, value) {
    document.querySelectorAll('[data-live="' + key + '"]').forEach(function (el) { el.textContent = value; });
  }

  // 과부하 경고 상태: null = 서버 렌더링 그대로, 그 외 = 조각 화면이 다시 그려져도 이 상태를 유지
  let overload = null;

  function overloadLimit() {
    const el = document.querySelector('[data-overload]');
    const v = el ? parseFloat(el.getAttribute('data-overload-limit')) : NaN;
    return isNaN(v) ? null : v;
  }

  function applyOverload() {
    if (overload === null) return;
    document.querySelectorAll('[data-overload]').forEach(function (el) {
      if (overload.show) el.textContent = '계량대를 비워 주세요 (누적 ' + Number(overload.grams).toFixed(1) + ' g)';
      el.hidden = !overload.show;
    });
  }

  function setOverload(show, grams) {
    overload = { show: show, grams: grams };
    applyOverload();
  }

  document.addEventListener('htmx:afterSwap', applyOverload);

  function trigger(name) {
    if (window.htmx) document.body.dispatchEvent(new CustomEvent(name, { bubbles: true }));
  }

  function handle(msg) {
    const d = msg.data || {};
    if (msg.channel === 'plc') {
      setDevice('plc', d.connected);
      if (d.count !== null && d.count !== undefined) setLive('plc.count', d.count);
    } else if (msg.channel === 'runs') {
      trigger('live-runs');
    } else if (msg.channel === 'scale') {
      if (d.type === 'device') {
        setDevice('scale', d.connected);
      } else if (d.type === 'live') {
        const el = document.getElementById('live-weight');
        if (el) {
          el.textContent = d.stable ? Number(d.grams).toFixed(1) + ' g' : '불안정';
          el.classList.toggle('unstable', !d.stable);
        }
        // 다시 읽은 화면에 남은 경고라도 계량대가 실제로 비워졌으면 숨긴다
        const limit = overloadLimit();
        if (d.stable && limit !== null && d.grams <= limit) {
          const shown = overload === null ? !!document.querySelector('[data-overload]:not([hidden])') : overload.show;
          if (shown) setOverload(false, d.grams);
        }
      } else if (d.type === 'overload') {
        setOverload(true, d.cumulative_g);
        beep();
      } else {
        if (d.type === 'removed') {
          const limit = overloadLimit();
          if (limit === null || d.cumulative_g <= limit) setOverload(false, d.cumulative_g);
        } else if (d.type === 'session') {
          setOverload(false, 0);
        } else if (d.type === 'sample') {
          overload = null;  // 새 측정값이 기록되면 서버 판단을 따른다
        }
        if (d.type === 'sample' && (d.result === 'under' || d.result === 'over')) beep();
        trigger('live-scale');
      }
    }
  }

  function connect() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(proto + '//' + location.host + '/ws');
    ws.onopen = function () { delay = 1000; };
    ws.onmessage = function (e) {
      try { handle(JSON.parse(e.data)); } catch (err) { /* 잘못된 메시지는 무시 */ }
    };
    ws.onclose = function () {
      setTimeout(connect, delay);
      delay = Math.min(delay * 2, 10000);
    };
  }

  connect();
})();

// 푸터 시계: 한국 표준시 기준 날짜(요일) 시각을 1초마다 갱신한다.
(function () {
  const el = document.getElementById('clock');
  if (!el) return;
  const fmt = new Intl.DateTimeFormat('ko-KR', {
    timeZone: el.dataset.tz || 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit',
    weekday: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  });
  function tick() {
    const p = {};
    fmt.formatToParts(new Date()).forEach(function (x) { p[x.type] = x.value; });
    const hour = p.hour === '24' ? '00' : p.hour;
    el.textContent = p.year + '-' + p.month + '-' + p.day + ' (' + p.weekday + ') ' + hour + ':' + p.minute + ':' + p.second;
  }
  tick();
  setInterval(tick, 1000);
})();
