/* Share buttons on articles: the phone's share sheet where there is one, otherwise copy the link. */
(function () {
  'use strict';
  var link = document.querySelector('link[rel=canonical]');
  var url = link ? link.href : location.href;
  var title = document.title;
  var touch = window.matchMedia && matchMedia('(pointer: coarse)').matches;
  var canShare = touch && !!navigator.share;
  if (!canShare && !(navigator.clipboard && navigator.clipboard.writeText)) return;

  document.querySelectorAll('.share-wrap').forEach(function (wrap) {
    var button = wrap.querySelector('button');
    var label = canShare ? button.textContent : 'Copy link';
    button.textContent = label;
    button.setAttribute('aria-live', 'polite');
    wrap.hidden = false;
    button.addEventListener('click', function () {
      if (window.argotTrack) window.argotTrack('share' + location.pathname, 'Share: ' + title);
      if (canShare) {
        navigator.share({ title: title, url: url }).catch(function () {});
        return;
      }
      navigator.clipboard.writeText(url).then(function () {
        button.textContent = 'Link copied';
        setTimeout(function () { button.textContent = label; }, 2000);
      }, function () { window.prompt('Copy this link:', url); });
    });
  });
})();
