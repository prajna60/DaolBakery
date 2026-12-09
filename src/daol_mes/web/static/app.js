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
      } else {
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
