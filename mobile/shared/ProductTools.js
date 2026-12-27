import React, {useEffect, useState} from 'react';
import {Alert, Text, View} from 'react-native';

function localDay() {
  const d=new Date();
  return [d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
}
function when(seconds){return new Date(seconds*1000).toLocaleString();}
function confirm(label, fn){Alert.alert(label,'This change will be applied to your account or gym.',[
  {text:'Cancel',style:'cancel'},{text:'Continue',onPress:fn}
]);}

export function ProductTools({request,role,ui}) {
  const {Card,Button,Field,Notice,useAction,styles}=ui;
  const tabs=role==='owner'?['Announcements','Membership freezes','Staff access','Trainer capacity','Attendance']:
    role==='trainer'?['Appointments','Coaching data','Announcements']:
    role==='receptionist'?['Attendance','Member lookup','Announcements']:
    ['Appointments','Coaching data','Membership freezes','Announcements'];
  const [tab,setTab]=useState(tabs[0]);
  return <>
    <Text style={styles.heading}>Gym tools</Text>
    <View style={styles.row}>{tabs.map(t=><Button key={t} label={t} secondary={tab!==t} onPress={()=>setTab(t)}/>)}</View>
    <Tool key={tab} {...{tab,request,role,ui}}/>
  </>;
}

function Tool({tab,request,role,ui}) {
  const {Card,Button,Field,Notice,useAction,styles}=ui;
  const [rows,setRows]=useState([]),[slots,setSlots]=useState([]),[members,setMembers]=useState([]);
  const [title,setTitle]=useState(''),[notes,setNotes]=useState(''),[day,setDay]=useState(localDay);
  const [start,setStart]=useState(''),[end,setEnd]=useState(''),[selected,setSelected]=useState(null);
  const [kind,setKind]=useState(role==='trainer'?'assessments':'goals');
  const [target,setTarget]=useState(''),[value,setValue]=useState(''),[unit,setUnit]=useState('');
  const [replaces,setReplaces]=useState(null),[limit,setLimit]=useState(''),[attendance,setAttendance]=useState(true),[membership,setMembership]=useState(false);
  const [freezeId,setFreezeId]=useState(null),[freezeCode,setFreezeCode]=useState('');
  const action=useAction();
  async function load(){
    if(tab==='Announcements')setRows(await request('/announcements'));
    if(tab==='Membership freezes')setRows(await request('/membership-freezes'));
    if(tab==='Attendance')setRows(await request('/staff/attendance?day='+encodeURIComponent(day)));
    if(tab==='Member lookup')setRows(await request('/staff/members?search='+encodeURIComponent(title)));
    if(tab==='Staff access')setRows((await request('/members')).filter(m=>m.role==='receptionist'));
    if(tab==='Trainer capacity')setRows(await request('/owner/trainers/capacity'));
    if(tab==='Appointments'){
      const [a,s]=await Promise.all([request('/appointments'),request('/availability')]);setRows(a);setSlots(s);
    }
    if(tab==='Coaching data'){
      if(role==='trainee')setRows(await request('/me/coaching-entries'));
      else {
        const m=(await request('/members')).filter(x=>x.role==='trainee');setMembers(m);
        if(selected){
          const r=await request('/trainees/'+selected+'/coaching-entries/'+kind).catch(e=>{
            if(e.status===403)return null;throw e;
          });setRows(r||[]);
          if(r===null)throw new Error('This trainee has not shared this category with you.');
        }
      }
    }
  }
  useEffect(()=>{action.run(load);},[request,tab,selected,kind]);
  const change=(path,method,body)=>action.run(async()=>{await request(path,method,body);await load();},'Saved.');
  const field=(label,v,set,extra={})=><Field label={label} value={v} onChangeText={set} {...extra}/>;
  const refresh=<Button label="Refresh" secondary disabled={action.busy} onPress={()=>action.run(load)}/>;
  const row=(id,content)=><View key={id} style={styles.record}>{content}</View>;
  const label=t=><Text style={styles.label}>{t}</Text>;
  const body=t=><Text style={styles.body}>{t}</Text>;
  function entry(){
    const data={kind,title,notes,day,target:target?Number(target):null,value:value?Number(value):null,unit};
    const path=role==='trainer'?'/trainees/'+selected+'/assessments':'/me/coaching-entry';
    action.run(async()=>{await request(path,'POST',data);setTitle('');setNotes('');setTarget('');setValue('');await load();},'Entry saved.');
  }
  function addSlot(){
    action.run(async()=>{
      const a=new Date(start),b=new Date(end);
      if(!Number.isFinite(a.getTime())||!Number.isFinite(b.getTime()))throw new Error('Enter local date and time as YYYY-MM-DDTHH:mm.');
      await request('/trainer/availability','POST',{starts_at:a.toISOString(),ends_at:b.toISOString()});setStart('');setEnd('');await load();
    },'Availability added.');
  }
  return <Card title={tab}>
    <Notice {...action}/>
    {tab==='Announcements'&&role==='owner'&&<>
      {field('Title',title,setTitle)}{field('Announcement',notes,setNotes,{multiline:true})}
      <Button label="Publish" disabled={action.busy||!title.trim()||!notes.trim()} onPress={()=>action.run(async()=>{
        await request('/owner/announcements','POST',{title,body:notes});setTitle('');setNotes('');await load();
      },'Announcement published.')}/>
    </>}
    {tab==='Announcements'&&rows.map(r=>row(r.id,<>{label(r.title)}{body(r.body)}
      {role==='owner'&&<Button label="Archive" secondary onPress={()=>confirm('Archive announcement?',()=>change('/owner/announcements/'+r.id,'DELETE'))}/>}</>))}
    {tab==='Appointments'&&<>
      {role==='trainer'&&<>
        {body('Enter times in your device’s local timezone.')}
        {field('Start · YYYY-MM-DDTHH:mm',start,setStart,{autoCapitalize:'none'})}
        {field('End · YYYY-MM-DDTHH:mm',end,setEnd,{autoCapitalize:'none'})}
        <Button label="Add availability" disabled={action.busy||!start||!end} onPress={addSlot}/>
      </>}
      {label('Available slots')}
      {replaces&&<Button label="Stop rescheduling" secondary onPress={()=>setReplaces(null)}/>}
      {slots.map(s=>row(s.id,<>{label(s.trainer_name)}{body(when(s.starts_at)+' – '+when(s.ends_at))}
        {role==='trainer'?<Button label="Remove slot" secondary onPress={()=>change('/trainer/availability/'+s.id,'DELETE')}/>:
        <Button label={replaces?'Reschedule here':'Request booking'} disabled={action.busy} onPress={()=>action.run(async()=>{
          await request('/appointments','POST',{slot_id:s.id,replaces_id:replaces});setReplaces(null);await load();
        },'Booking requested.')}/>}</>))}
      {label('My appointments')}
      {rows.map(r=>row(r.id,<>{label((role==='trainer'?r.trainee_name:r.trainer_name)+' · '+r.status)}
        {body(when(r.starts_at))}
        {['pending','accepted'].includes(r.status)&&r.starts_at*1000>Date.now()&&<View style={styles.row}>
          {role==='trainer'&&r.status==='pending'&&['accepted','rejected'].map(status=><Button key={status} label={status==='accepted'?'Accept':'Reject'} secondary onPress={()=>change('/appointments/'+r.id,'PUT',{status})}/>)}
          <Button label="Cancel" secondary onPress={()=>confirm('Cancel appointment?',()=>change('/appointments/'+r.id,'PUT',{status:'cancelled'}))}/>
          {role==='trainee'&&<Button label="Reschedule" secondary onPress={()=>setReplaces(r.id)}/>}
        </View>}</>))}
    </>}
    {tab==='Membership freezes'&&<>
      {role==='trainee'&&<>
        {field('Start · YYYY-MM-DD',start,setStart)}{field('End · YYYY-MM-DD',end,setEnd)}
        <Button label="Request freeze" disabled={action.busy||!start||!end} onPress={()=>change('/me/membership-freeze','POST',{starts_on:start,ends_on:end})}/>
      </>}
      {rows.map(r=>row(r.id,<>{label((role==='owner'?'Member '+r.user_id+' · ':'')+r.status)}{body(r.starts_on+' to '+r.ends_on)}
        {role==='owner'&&r.status==='pending'&&<>
          <Button label="Approve" onPress={()=>setFreezeId(r.id)}/>
          <Button label="Reject" secondary onPress={()=>change('/owner/membership-freezes/'+r.id,'PUT',{accept:false})}/>
          {freezeId===r.id&&<>{field('Authenticator code for online memberships',freezeCode,setFreezeCode,{keyboardType:'number-pad'})}
            <Button label="Confirm approval" onPress={()=>{change('/owner/membership-freezes/'+r.id,'PUT',{accept:true,code:freezeCode});setFreezeId(null);setFreezeCode('');}}/></>}
        </>}</>))}
    </>}
    {tab==='Attendance'&&<>
      {field('Date · YYYY-MM-DD',day,setDay)}
      {rows.map(r=>row(r.user_id,body(r.name+' · '+r.day)))}
    </>}
    {tab==='Member lookup'&&<>
      {field('Name or member code',title,setTitle)}
      {rows.map(r=>row(r.id,<>{label(r.name+' · '+(r.member_code||''))}{body((r.membership||'No membership')+' · '+(r.membership_end||'—'))}</>))}
    </>}
    {tab==='Staff access'&&rows.map(r=>row(r.id,<>{label(r.name+' · '+r.email)}
      {selected!==r.id?<Button label="Edit permissions" secondary onPress={()=>action.run(async()=>{
        const p=await request('/owner/staff/'+r.id+'/permissions');setAttendance(!!p.attendance);setMembership(!!p.memberships);setSelected(r.id);
      })}/>:<>
        <Button label={'Attendance · '+(attendance?'On':'Off')} secondary={!attendance} onPress={()=>setAttendance(!attendance)}/>
        <Button label={'Membership lookup · '+(membership?'On':'Off')} secondary={!membership} onPress={()=>setMembership(!membership)}/>
        <Button label="Save permissions" onPress={()=>action.run(async()=>{await request('/owner/staff/'+r.id+'/permissions','PUT',{attendance,memberships:membership});setSelected(null);},'Permissions saved.')}/>
      </>}</>))}
    {tab==='Trainer capacity'&&rows.map(r=>row(r.id,<>{label(r.name+' · '+r.assigned+' assigned')}
      {body('Limit · '+(r.max_trainees||'Unlimited'))}
      {selected===r.id?<>{field('Maximum trainees',limit,setLimit,{keyboardType:'number-pad'})}
        <Button label="Save limit" onPress={()=>action.run(async()=>{await request('/owner/trainers/'+r.id+'/capacity','PUT',{max_trainees:Number(limit)});setSelected(null);await load();},'Limit saved.')}/></>:
        <Button label="Set limit" secondary onPress={()=>{setSelected(r.id);setLimit(String(r.max_trainees||10));}}/>}</>))}
    {tab==='Coaching data'&&<>
      {role==='trainer'&&<>
        {label('Assigned trainee')}<View style={styles.row}>{members.map(m=><Button key={m.id} label={m.name} secondary={selected!==m.id} onPress={()=>{setSelected(m.id);setRows([]);}}/>)}</View>
      </>}
      <View style={styles.row}>{['goals','nutrition','assessments'].map(k=><Button key={k} label={k} secondary={kind!==k} onPress={()=>{setKind(k);setRows([]);}}/>)}</View>
      {(role==='trainee'&&kind!=='assessments'||role==='trainer'&&kind==='assessments'&&selected)&&<>
        {field('Title',title,setTitle)}{field('Date · YYYY-MM-DD',day,setDay)}
        {field('Notes',notes,setNotes,{multiline:true})}
        {field('Target (optional)',target,setTarget,{keyboardType:'decimal-pad'})}
        {field('Value (optional)',value,setValue,{keyboardType:'decimal-pad'})}
        {field('Unit (optional)',unit,setUnit)}
        <Button label="Add entry" disabled={action.busy||!title.trim()} onPress={entry}/>
      </>}
      {rows.filter(r=>r.kind===kind).map(r=>row(r.id,<>{label(r.data.title+' · '+r.data.day)}{body(r.data.notes)}
        {body([r.data.value,r.data.unit,r.data.target?'Target '+r.data.target:''].filter(v=>v!==null&&v!=='').join(' · '))}
        {role==='trainee'&&r.kind!=='assessments'&&<Button label="Delete entry" secondary onPress={()=>confirm('Delete entry?',()=>change('/me/coaching-entries/'+r.id,'DELETE'))}/>}</>))}
    </>}
    {refresh}
  </Card>;
}
