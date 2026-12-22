/* GoalWorld 404 quick-search helper — loaded exclusively on 404.html.
   Namespace-safe IIFE: no global const/let declarations. */
(function () {
  var nf = document.querySelector("[data-nf-search]");
  if (!nf) return;
  var MAP = [
    ["universe|timeline|atlas|map|kuiper|pavilion|coil|yggdrasil", "/universe.html"],
    ["lore|about|story|character|neo|book|studio|dossier", "/dossier.html"],
    ["faq|question|help|wallet|token", "/faq.html"],
    ["press|logo|kit|media|asset", "/press.html"],
    ["roadmap|plan|next", "/roadmap.html"],
    ["live|hackathon|status|project", "/live.html"],
    ["read|reader|fractured", "/reader.html"],
    ["play|game|match|goalchain", "https://play.goalworld.fun/"],
    ["privacy|data|cookie", "/privacy.html"],
    ["terms|legal", "/terms.html"]
  ];
  nf.addEventListener("submit", function (e) {
    e.preventDefault();
    var v = nf.querySelector("input").value.toLowerCase();
    for (var i = 0; i < MAP.length; i++) {
      if (new RegExp(MAP[i][0]).test(v)) {
        location.href = MAP[i][1];
        return;
      }
    }
    var hint = nf.querySelector("[data-nf-hint]");
    if (hint) hint.textContent = "No match — try lore, faq, press, roadmap, live, read or play.";
  });
})();
