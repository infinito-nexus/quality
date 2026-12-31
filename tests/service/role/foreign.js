const [policy, baseUrl, cdnOrigin, ...urls] = process.argv.slice(2);
const { isForeign } = require(policy);

process.stdout.write(JSON.stringify(urls.filter((url) => isForeign(url, baseUrl, cdnOrigin))));
