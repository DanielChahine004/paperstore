// Where the papers live and how to sign in. ?repo=owner/name overrides repo for one visit.
window.PAPERSTORE = {
	repo: "DanielChahine004/thesis-papers",   // a private GitHub repo laid out as a paper store
	branch: "main",
	auth: "https://paperstore-auth.daniel-chahine004.workers.dev",   // the sign-in helper (worker/); empty: paste a token
	app: "paperstore-daniel",                  // the GitHub App behind that sign-in: named at sign-in, and where it is given more repositories
	demo: "demo/",                             // ?demo opens this read-only sample store instead
};
