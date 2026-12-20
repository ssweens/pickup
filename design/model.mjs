// One request through Pi's installed provider runtime. No agent, tools or session.
import {json} from 'node:stream/consumers';
import {pathToFileURL} from 'node:url';

try {
  // Python may still be writing a long conversation when Node starts.
  const {model, prompt, payload} = await json(process.stdin);
  const {ModelRuntime} = await import(pathToFileURL(process.argv[2]).href);
  const runtime = await ModelRuntime.create({allowModelNetwork:false});
  const split = model.indexOf('/');
  const route = runtime.getModel(model.slice(0,split), model.slice(split+1));
  if (!route) throw new Error('Model not available in Pi: '+model);
  const reply = await runtime.completeSimple(route, {
    systemPrompt:prompt,
    messages:[{role:'user',content:payload,timestamp:Date.now()}],
  }, {signal:AbortSignal.timeout(85000), maxRetries:0});
  if (reply.stopReason !== 'stop') throw new Error(reply.errorMessage || 'Model stopped: '+reply.stopReason);
  const text = reply.content.filter(b=>b.type==='text').map(b=>b.text).join('');
  console.log(JSON.stringify({text,model:reply.provider+'/'+reply.model,tokens:reply.usage.totalTokens}));
} catch(error) {
  console.log(JSON.stringify({error:error.message}));
  process.exitCode=1;
}
