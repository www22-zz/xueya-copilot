/* Requirement 1: the legacy spring ring/dot pointer is retired; native cursors now come from CSS. Kept as a minimal stub for the existing script tag. */
(() => {
  // Minimal compatibility shape in case stale references still call window.XueyaOriginalPointer.create().
  window.XueyaOriginalPointer={create:()=>({hide(){}})};
})();
