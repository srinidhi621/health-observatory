import {build} from '../cloud-preflight/node_modules/esbuild/lib/main.js'
export async function bundle(){await build({nodePaths:['../cloud-preflight/node_modules'],entryPoints:['entry.mjs'],outfile:'dist/worker.js',bundle:true,minify:true,platform:'browser',format:'esm',external:['cloudflare:workers'],target:'es2022'})}
