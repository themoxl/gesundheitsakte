// Sets <html data-design> before the first paint (docs/design.md §5). External file because the CSP forbids
// inline scripts. Keep in sync with src/core/design.ts.
;(function () {
  var K = 'gesundheitsakte.design'
  var C = { daemmerung: '#322b44', sternenlicht: '#0e1824', polarlicht: '#13252a' }
  var d = 'daemmerung'
  try {
    var s = localStorage.getItem(K)
    if (s && C[s]) d = s
  } catch (e) {
    /* storage blocked: default design */
  }
  var h = document.documentElement
  h.setAttribute('data-design', d)
  h.style.colorScheme = 'dark'
  var m = document.querySelector('meta[name="theme-color"]')
  if (m) m.content = C[d]
})()
