import * as SecureStore from 'expo-secure-store';

const key=(user,day)=>'gymmate.workout.'+user+'.'+day;
export async function saveLocal(user,day,draft){
  const k=key(user,day), raw=JSON.stringify(draft).replace(/[\u007f-\uffff]/g,c=>'\\u'+c.charCodeAt(0).toString(16).padStart(4,'0')), chunks=raw.match(/[\s\S]{1,900}/g)||[];
  // A new generation keeps an interrupted write from replacing a valid draft.
  const generation=Date.now().toString(36);
  for(let i=0;i<chunks.length;i++)await SecureStore.setItemAsync(k+'.'+generation+'.'+i,chunks[i]);
  const old=await SecureStore.getItemAsync(k);
  await SecureStore.setItemAsync(k,JSON.stringify({generation,count:chunks.length}));
  if(old)await removeChunks(k,JSON.parse(old));
}
async function removeChunks(k,meta){
  for(let i=0;i<meta.count;i++)await SecureStore.deleteItemAsync(k+'.'+meta.generation+'.'+i);
}
export async function readLocal(user,day){
  const k=key(user,day), raw=await SecureStore.getItemAsync(k);
  if(!raw)return null;
  const meta=JSON.parse(raw);let result='';
  for(let i=0;i<meta.count;i++){
    const part=await SecureStore.getItemAsync(k+'.'+meta.generation+'.'+i);
    if(part===null)throw new Error('The local draft is incomplete.');
    result+=part;
  }
  return JSON.parse(result);
}
export async function clearLocal(user,day){
  const k=key(user,day), raw=await SecureStore.getItemAsync(k);
  if(raw){await SecureStore.deleteItemAsync(k);await removeChunks(k,JSON.parse(raw));}
}
