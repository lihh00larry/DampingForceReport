(async () => {
  async function ready() { await loadConfig(); tab("publishedPanel"); }
  api("/session").then(async session => {
    user = session.user; await ready();
    $("loginForm").querySelector("button").disabled = false;
  }).catch(error => notice(error.message, true)).finally(() => { hideBusyOverlay(); });

  handle(a,"click",()=>tab("publishedPanel")); handle(b,"click",()=>tab("publishedPanel"));
})();
