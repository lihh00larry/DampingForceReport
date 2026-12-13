(async () => {
  async function ready() { await loadConfig(); tab("queryPanel"); }
  api("/session").then(async session => {
    user = session.user; csrf = session.csrf; await ready();
  }).catch(error => { notice(error.message, true); }).finally(() => {
    $("loginForm").querySelector("button").disabled = false;
  });

  handle(a,"click",()=>tab("publishedPanel")); handle(b,"click",()=>tab("publishedPanel")); handle(c,"click",()=>tab("publishedPanel"));
})();
