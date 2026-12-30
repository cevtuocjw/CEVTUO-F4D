(function () {
  'use strict';

  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  /* ---------- 入场：逐块升起；不靠动画也能读 ---------- */
  var revealEls = [].slice.call(document.querySelectorAll('[data-reveal]'));
  if ('IntersectionObserver' in window && !reduceMotion) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          entry.target.classList.add('is-in');
          io.unobserve(entry.target);
        }
      });
    }, { threshold: 0.1, rootMargin: '0px 0px -6% 0px' });
    revealEls.forEach(function (el) { io.observe(el); });
    // 兜底：无论滚没滚到，5 秒后全部显示，避免任何环境下内容停在 opacity:0
    setTimeout(function () { revealEls.forEach(function (el) { el.classList.add('is-in'); }); }, 5000);
  } else {
    revealEls.forEach(function (el) { el.classList.add('is-in'); });
  }

  /* ---------- 现场演示：片名 → F4D 会生成什么 ---------- */
  var SEASON_NUM = { '第一季': 1, '第二季': 2, '第三季': 3, '第四季': 4, '第五季': 5 };
  var state = { type: 'movie' };

  var elTitle = document.getElementById('bTitle');
  var elYear = document.getElementById('bYear');
  var elSeason = document.getElementById('bSeason');
  var elSeasonField = document.getElementById('bSeasonField');
  var bMovie = document.getElementById('bMovie');
  var bTv = document.getElementById('bTv');
  var bCmd = document.getElementById('bCmd');
  var bFiles = document.getElementById('bFiles');
  var bNote = document.getElementById('bNote');

  function esc(s) {
    return s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function pad2(n) { return n < 10 ? '0' + n : '' + n; }

  function render() {
    var title = (elTitle.value || '').trim();
    var year = (elYear.value || '').trim();
    var cmd = state.type === 'tv'
      ? '下载影视 ' + (title || '片名') + ' ' + (elSeason.value || '第一季')
      : '下载影视 ' + (title || '片名') + (year ? ' ' + year : '');
    bCmd.innerHTML = '<span class="prompt">$ ' + esc(cmd) + '</span>';

    var files = [];
    var note = '';
    var warn = false;

    if (state.type === 'tv') {
      var season = elSeason.value || '第一季';
      var sn = SEASON_NUM[season] || 1;
      var base = title.replace(/\s*(第[一二三四五六七八九十]+季|Season\s*\d+)\s*$/i, '').trim() || title || '剧名';
      files.push(esc(base) + ' ' + esc(season) + (year ? ' (' + esc(year) + ')' : '') + '/');
      files.push(esc(base) + ' S' + pad2(sn) + 'E01.mp4');
      files.push(esc(base) + ' S' + pad2(sn) + 'E02.mp4');
      files.push('…按豆瓣总集数一路编号到 ' + esc(base) + ' S' + pad2(sn) + 'E' + pad2(6) + '.mp4');
      note = '电视剧：先删掉末尾的季名再加进命令也可以（脚本会从片名里解析季号）。简介条目至少 2 个带集号的播放链接才算剧集。';
    } else {
      files.push(esc(title || '片名') + (year ? ' (' + esc(year) + ')' : '') + ' 1080p.mp4');
      note = '清晰度以校验出的最高档为准：4K / 蓝光 / 1080p / 720p / 480p。';
    }

    /* 示例结果 */
    if (title === '示例电影' && year === '2026' && state.type === 'movie') {
      files = ['示例电影 (2026) 1080p.mp4'];
      note = '示例：清晰度取校验通过的最高档；实际片源与清晰度以搜索校验结果为准。';
    } else if (title === '示例剧集' && state.type === 'tv' && elSeason.value === '第二季') {
      files = ['示例剧集 第二季 (2026)/', '示例剧集 S02E01.mp4', '示例剧集 S02E02.mp4', '示例剧集 S02E03.mp4', '示例剧集 S02E04.mp4', '示例剧集 S02E05.mp4', '示例剧集 S02E06.mp4'];
      note = '示例：电视剧建子目录「剧名 季 (年份)/」，文件按 SxxExx 命名；总集数以条目页为准。';
    } else if (title === '示例影片' && (year === '1999' || !year) && state.type === 'movie') {
      files = ['示例影片 (1999) 720p.mp4'];
      note = '示例：IMDb 链接只取片名，再到条目页补年份与集数。';
    } else if (title === '常见片名') {
      files = ['先列出 5 个候选，不下载、不弹窗'];
      note = '歧义片名：带上年份重跑，例如「下载影视 常见片名 2021」。';
      warn = true;
    }

    bFiles.innerHTML = files.map(function (f) { return '<span>' + f + '</span>'; }).join('');
    bNote.textContent = note;
    bNote.className = 'builder__note' + (warn ? ' warn' : '');
  }

  function setType(t) {
    state.type = t;
    bMovie.setAttribute('aria-pressed', String(t === 'movie'));
    bTv.setAttribute('aria-pressed', String(t === 'tv'));
    elSeasonField.hidden = t !== 'tv';
    render();
  }

  if (bMovie && bTv) {
    bMovie.addEventListener('click', function () { setType('movie'); });
    bTv.addEventListener('click', function () { setType('tv'); });
    elTitle.addEventListener('input', render);
    elYear.addEventListener('input', render);
    elSeason.addEventListener('change', render);

    [].forEach.call(document.querySelectorAll('[data-example]'), function (btn) {
      btn.addEventListener('click', function () {
        var k = btn.getAttribute('data-example');
        if (k === 'movie') { elTitle.value = '示例电影'; elYear.value = '2026'; setType('movie'); }
        if (k === 'series') { elTitle.value = '示例剧集'; elYear.value = '2026'; elSeason.value = '第二季'; setType('tv'); }
        if (k === 'imdb') { elTitle.value = '示例影片'; elYear.value = '1999'; setType('movie'); }
        if (k === 'ambiguous') { elTitle.value = '常见片名'; elYear.value = ''; setType('movie'); }
      });
    });
    render();
  }

  /* ---------- 三种任务形态（示例数据） ---------- */
  var CASES = {
    movie: {
      plate: [
        '类型    电影 · 正片',
        '条目    示例电影 (2026)',
        '站点    努努影院 · 正片',
        '线路    cdn-1.example  1920x1080  103 段   主源',
        '        cdn-2.example  1920x1080  2879 段  备源',
        '        cdn-3.example  1920x1080  2851 段  备源',
        '落盘    示例电影 (2026) 1080p.mp4',
        '状态    全部完成（1/1）'
      ].join('\n'),
      title: '正片 · 1920×1080 · 多条备源',
      desc: '电影正片线路解出多条 1080p 流，全部通过「主清单 → 变体 → 首片 ts」校验；首条交给 Downie 4 做主源，其余留作备源，失败时自动换源重提交。（以下均为示例数据）'
    },
    series: {
      plate: [
        'dry-run 示例剧集 第二季',
        '条目    电视剧 · 6 集',
        '站点    努努影院',
        '校验    6/6 集可播',
        '保存    ~/Downloads/示例剧集 第二季 (2026)/',
        '文件    示例剧集 S02E01.mp4',
        '        示例剧集 S02E02.mp4',
        '        示例剧集 S02E03.mp4',
        '        示例剧集 S02E04.mp4',
        '        示例剧集 S02E05.mp4',
        '        示例剧集 S02E06.mp4'
      ].join('\n'),
      title: '第二季 · 6 集 · 6/6 集校验可播',
      desc: '电视剧整季逐集校验：每集都拉通主清单、变体和首片 ts；建子目录「示例剧集 第二季 (2026)/」，文件按 S02E01 到 S02E06 命名。'
    },
    imdb: {
      plate: [
        'dry-run https://www.imdb.com/title/tt0000000/',
        '取片名  示例影片',
        '条目    示例影片 (1999) · 电影',
        '片源    720p',
        '保存    ~/Downloads',
        '文件    示例影片 (1999) 720p.mp4'
      ].join('\n'),
      title: 'IMDb → 条目页 → 720p',
      desc: 'IMDb 网页拦爬虫时改走 suggestion 接口取片名；条目页补年份，再找源并逐条校验。'
    }
  };

  var tabs = [].slice.call(document.querySelectorAll('.tabs [role="tab"]'));
  var scPlate = document.getElementById('scPlate');
  var scTitle = document.getElementById('scTitle');
  var scDesc = document.getElementById('scDesc');
  var scPanel = document.getElementById('scPanel');

  function showCase(key, focusTab) {
    var c = CASES[key];
    if (!c) return;
    scPlate.textContent = c.plate;
    scTitle.textContent = c.title;
    scDesc.textContent = c.desc;
    tabs.forEach(function (t) {
      var on = t.getAttribute('data-case') === key;
      t.setAttribute('aria-selected', String(on));
      t.setAttribute('tabindex', on ? '0' : '-1');
      if (on) {
        scPanel.setAttribute('aria-labelledby', t.id);
        if (focusTab) t.focus();
      }
    });
  }
  tabs.forEach(function (t, i) {
    t.addEventListener('click', function () { showCase(t.getAttribute('data-case')); });
    t.addEventListener('keydown', function (e) {
      if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
      e.preventDefault();
      var next = (i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length;
      showCase(tabs[next].getAttribute('data-case'), true);
    });
  });
})();
