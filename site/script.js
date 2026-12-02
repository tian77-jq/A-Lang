/* ============================================================
   A-Lang 项目主页 — 轻量交互
   纯原生 JS，无任何依赖。仅：复制按钮 + 锚点平滑滚动回退。
   ============================================================ */
(function () {
  'use strict';

  /* ---------- 复制按钮 ---------- */
  // data-copy：直接复制属性值；data-copy-target：复制指定元素 textContent
  var buttons = document.querySelectorAll('[data-copy], [data-copy-target]');

  function getText(btn) {
    if (btn.hasAttribute('data-copy-target')) {
      var target = document.getElementById(btn.getAttribute('data-copy-target'));
      return target ? target.textContent : '';
    }
    return btn.getAttribute('data-copy') || '';
  }

  function flash(btn, text) {
    var original = btn.textContent;
    btn.textContent = text;
    btn.classList.add('copied');
    window.setTimeout(function () {
      btn.textContent = original;
      btn.classList.remove('copied');
    }, 1600);
  }

  function fallbackCopy(text) {
    var ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) { /* 忽略 */ }
    document.body.removeChild(ta);
  }

  Array.prototype.forEach.call(buttons, function (btn) {
    btn.addEventListener('click', function () {
      var text = getText(btn);
      if (!text) return;

      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(function () {
          flash(btn, '已复制 ✓');
        }).catch(function () {
          fallbackCopy(text);
          flash(btn, '已复制 ✓');
        });
      } else {
        fallbackCopy(text);
        flash(btn, '已复制 ✓');
      }
    });
  });

  /* ---------- 锚点平滑滚动回退 ---------- */
  // CSS 的 scroll-behavior 已处理；此处兼容不支持的环境
  var supportsSmooth = 'scrollBehavior' in document.documentElement.style;
  if (!supportsSmooth) {
    Array.prototype.forEach.call(document.querySelectorAll('a[href^="#"]'), function (link) {
      link.addEventListener('click', function (e) {
        var id = link.getAttribute('href').slice(1);
        var target = document.getElementById(id);
        if (!target) return;
        e.preventDefault();
        target.scrollIntoView();
      });
    });
  }
})();
