// Metro's image loader expects image-size 1.x's callable path API.
// Adapt it to the patched 2.x byte-array API until Expo upgrades Metro.
const fs=require('fs');
const path=require('path');
const file=path.join(path.dirname(require.resolve('metro/package.json')),'src','Assets.js');
const old='var _imageSize = _interopRequireDefault(require("image-size"));';
const replacement='var _imageSize = { default: function(input) { return require("image-size").imageSize(typeof input === "string" ? require("fs").readFileSync(input) : input); } };';
const source=fs.readFileSync(file,'utf8');
if(source.includes(replacement))process.exit(0);
if(!source.includes(old))throw new Error('Metro image loader changed. Review the image-size compatibility adapter.');
fs.writeFileSync(file,source.replace(old,replacement));
