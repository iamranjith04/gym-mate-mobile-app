import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator, Alert, Animated, AppState, Image, Linking, Modal, Platform, Pressable, Share, ScrollView, StatusBar, StyleSheet,
  Text, TextInput, View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import MapView, { Callout, Marker } from 'react-native-maps';
import * as Location from 'expo-location';
import * as SecureStore from 'expo-secure-store';
import {ProductTools} from './ProductTools';
import {saveLocal,readLocal,clearLocal} from './WorkoutStorage';

const palette = {
  background: '#191525', surface: '#262036', line: '#46385D',
  text: '#F6F0FF', muted: '#BDB1D0', accent: '#C4A0FF', error: '#FFB1A8',
};

const photos = {
  workout: require('./assets/workout.jpg'),
  equipment: require('./assets/equipment.jpg'),
  gym: require('./assets/gym.jpg'),
};

function PhotoBanner({ photo, eyebrow, title, subtitle, action, onPress }) {
  return <View style={styles.photoBanner}>
    <Image source={photos[photo]} style={styles.bannerImage} resizeMode="cover" accessibilityElementsHidden importantForAccessibility="no" />
    <View style={styles.bannerShade} />
    <View style={styles.bannerContent}>
      <Text style={styles.bannerEyebrow}>{eyebrow}</Text>
      <Text accessibilityRole="header" style={styles.bannerTitle}>{title}</Text>
      {!!subtitle && <Text style={styles.bannerSubtitle}>{subtitle}</Text>}
      {!!action && <Pressable accessibilityRole="button" onPress={onPress} style={({pressed})=>[styles.bannerButton,pressed&&styles.dim]}>
        <Text style={styles.buttonText}>{action}  →</Text>
      </Pressable>}
    </View>
  </View>;
}

function DashboardIntro({ eyebrow, title, subtitle }) {
  return <View style={styles.dashboardIntro}>
    <Text style={styles.eyebrow}>{eyebrow}</Text>
    <Text accessibilityRole="header" style={styles.greeting}>{title}</Text>
    <Text style={styles.body}>{subtitle}</Text>
  </View>;
}

function QuickLink({ symbol, title, subtitle, onPress }) {
  return <Pressable accessibilityRole="button" onPress={onPress} style={({pressed})=>[styles.quickLink,pressed&&styles.dim]}>
    <View style={styles.quickIcon}><Text style={styles.quickSymbol}>{symbol}</Text></View>
    <View style={styles.resultCopy}><Text style={styles.label}>{title}</Text><Text style={styles.smallBody}>{subtitle}</Text></View>
    <Text style={styles.chevron}>›</Text>
  </Pressable>;
}

function SummaryTile({ value, label }) {
  return <View style={styles.summaryTile}><Text style={styles.eyebrow}>{label}</Text><Text style={styles.summaryValue}>{value}</Text></View>;
}

function WeekStrip({ selected, onSelect }) {
  const monday=new Date();
  monday.setHours(12,0,0,0);
  monday.setDate(monday.getDate()-(monday.getDay()+6)%7);
  const days=Array.from({length:7},(_,index)=>{
    const date=new Date(monday);
    date.setDate(monday.getDate()+index);
    const key=[date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-');
    return {date,key};
  });
  return <View style={styles.weekStrip}>
    {days.map(({date,key})=><Pressable key={key} accessibilityRole="button"
      accessibilityLabel={date.toLocaleDateString(undefined,{weekday:'long',month:'long',day:'numeric'})}
      accessibilityState={{selected:selected===key}} onPress={()=>onSelect(key)} style={styles.weekDay}>
      <Text style={styles.weekLabel}>{date.toLocaleDateString(undefined,{weekday:'short'})}</Text>
      <View style={[styles.weekNumber,selected===key&&styles.weekNumberActive]}>
        <Text style={[styles.weekNumberText,selected===key&&styles.weekNumberTextActive]}>{date.getDate()}</Text>
      </View>
    </Pressable>)}
  </View>;
}

function scheduledDefinition(schedule, day, start, duration) {
  const date=new Date(`${day}T12:00:00`);
  const weekday=date.toLocaleDateString('en-US',{weekday:'long'});
  const dayOfWeek=date.getDay();
  const numbered=Object.keys(schedule||{}).filter(key=>/^Day\s+\d+$/i.test(key))
    .sort((a,b)=>Number(a.match(/\d+/)[0])-Number(b.match(/\d+/)[0]));
  const elapsed=start?Math.round((Date.parse(day+'T00:00:00Z')-Date.parse(start+'T00:00:00Z'))/86400000):null;
  if(elapsed!=null&&(elapsed<0||(duration&&elapsed>=duration)))return null;
  const cycleIndex=numbered.length?(elapsed??((dayOfWeek+6)%7))%numbered.length:0;
  return schedule?.[weekday]||schedule?.[day]||(numbered.length?schedule[numbered[cycleIndex]]:null)||schedule?.[String(dayOfWeek)];
}

function AssignedDaySummary({ plans, day, onNavigate }) {
  const entries=(plans||[]).map(plan=>({plan,definition:scheduledDefinition(plan.schedule,day,plan.start_date,plan.duration_days)})).filter(item=>item.definition);
  const list=value=>Array.isArray(value)?value:value?[value]:[];
  if (!entries.length) return null;
  return <Card title="Scheduled training">
    {entries.map(({plan,definition})=><View key={plan.id} style={styles.record}>
      <Text style={styles.label}>{plan.name}</Text>
      {definition.rest_day?<Text style={styles.body}>Rest day</Text>:<>
        {!!list(definition.workout).length&&<Text style={styles.body}>Workout · {list(definition.workout).map(item=>typeof item==='string'?item:item?.exercise||item?.name).filter(Boolean).join(' · ')}</Text>}
        {!!list(definition.diet).length&&<Text style={styles.body}>Meals · {list(definition.diet).map(item=>typeof item==='string'?item:item?.meal||item?.type).filter(Boolean).join(' · ')}</Text>}
      </>}
    </View>)}
    <Button label="View assigned plans" secondary onPress={()=>onNavigate('assigned')} />
  </Card>;
}

function WorkspaceHome({ user, request, onNavigate }) {
  const [data,setData]=useState(null);
  const [selectedDay,setSelectedDay]=useState(localDay);
  const action=useAction();
  const owner=user.role==='owner', trainee=user.role==='trainee';
  async function load() {
    if (trainee) {
      const [plan,assigned]=await Promise.all([
        request(`/trainees/${user.id}/plans/${localDay()}`),
        request(`/trainees/${user.id}/assigned-plans`),
      ]);
      setData({plan,assigned});
    } else if (owner) {
      const [overview,jobs,requests,notifications]=await Promise.all([
        request('/owner/overview?day='+localDay()),request('/owner/applications'),request('/owner/membership-requests'),request('/owner/notifications'),
      ]);
      setData({overview,pending:[...jobs,...requests].filter(item=>item.status==='pending').length,unread:notifications.filter(item=>!item.read).length});
    } else {
      const [members,templates]=await Promise.all([request('/trainer/overview?day='+localDay()),request('/templates')]);
      setData({members,templates});
    }
  }
  useEffect(()=>{action.run(load);},[request,user.id,user.role]);
  const date=new Date().toLocaleDateString(undefined,{weekday:'long',month:'short',day:'numeric'});
  const firstName=user.name?.trim().split(/\s+/)[0]||'there';
  const hasScheduledWorkout=trainee&&data?.assigned?.some(plan=>{
    const definition=scheduledDefinition(plan.schedule,localDay(),plan.start_date,plan.duration_days);
    return !definition?.rest_day&&!!definition?.workout?.length;
  });
  if (trainee) return <>
    <DashboardIntro eyebrow={date} title={`Hi, ${firstName}.`} subtitle="Your training day at a glance." />
    <PhotoBanner photo="workout" eyebrow="Training" title={data?.plan?.workout||hasScheduledWorkout?'Today’s workout':'Workout log'}
      subtitle={data?.plan?.workout_done?'Marked complete':data?.plan?.workout||hasScheduledWorkout?'Your daily plan is ready':'Record your training session'}
      action="Open workout log" onPress={()=>onNavigate('workouts')} />
    <Notice {...action} />
    <Text accessibilityRole="header" style={styles.sectionTitle}>This week</Text>
    <WeekStrip selected={selectedDay} onSelect={setSelectedDay} />
    <AssignedDaySummary plans={data?.assigned} day={selectedDay} onNavigate={onNavigate} />
    <DailyPlan key={selectedDay} request={request} traineeId={user.id} compact initialDate={selectedDay} />
    <Text accessibilityRole="header" style={styles.sectionTitle}>Your training</Text>
    {!!user.gym_id&&<Button label="Check in at gym" secondary disabled={action.busy} onPress={()=>action.run(()=>request('/me/check-in','POST',{day:localDay()}),'Gym check-in recorded.')}/>}
    <QuickLink symbol="▤" title="Workout and diet plans" subtitle={data?.assigned?.length?`${data.assigned.length} assigned plan(s)`:'View your assigned schedules'} onPress={()=>onNavigate('assigned')} />
    <QuickLink symbol="↗" title="Workout progress" subtitle="Review your training history" onPress={()=>onNavigate('workout-progress')} />
    {!!user.gym_id&&<QuickLink symbol="◎" title="Coaching messages" subtitle="Message your assigned trainer" onPress={()=>onNavigate('messages')}/>}
    <QuickLink symbol="⌖" title="Find gyms" subtitle="Explore nearby memberships" onPress={()=>onNavigate('gyms')} />
  </>;
  if (owner) return <>
    <DashboardIntro eyebrow="Owner workspace" title="Gym dashboard" subtitle="Manage your people and gym activity." />
    <View style={styles.summaryRow}>
      <SummaryTile label="Trainers" value={data?.overview.trainers??'—'} />
      <SummaryTile label="Trainees" value={data?.overview.trainees??'—'} />
    </View>
    <PhotoBanner photo="gym" eyebrow="Gym management" title="Your gym"
      subtitle={data?`${data.pending} pending requests`:'Review gym activity'} action="Review requests" onPress={()=>onNavigate('requests')} />
    <Notice {...action} />
    <View style={styles.summaryRow}><SummaryTile label="Expiring in 7 days" value={data?.overview.expiring??'—'}/><SummaryTile label="Unassigned" value={data?.overview.unassigned??'—'}/><SummaryTile label="Check-ins today" value={data?.overview.checkins_today??'—'}/></View>
    {!!data?.overview.workload.length&&<Card title="Trainer workload">{data.overview.workload.map(t=><Text key={t.id} style={styles.body}>{t.name} · {t.trainees} trainees</Text>)}</Card>}
    <Text accessibilityRole="header" style={styles.sectionTitle}>Manage your gym</Text>
    <QuickLink symbol="◎" title="Members" subtitle="Trainers, trainees and profiles" onPress={()=>onNavigate('members-hub')} />
    <QuickLink symbol="▤" title="Forms" subtitle="Manage onboarding forms" onPress={()=>onNavigate('forms')} />
    <QuickLink symbol="↗" title="Reports" subtitle="Membership activity and renewals" onPress={()=>onNavigate('reports')}/>
    <QuickLink symbol="◈" title="Memberships" subtitle="Plans and pricing" onPress={()=>onNavigate('memberships')} />
    <QuickLink symbol="₹" title="Payments" subtitle="Payment account and transactions" onPress={()=>onNavigate('payments')} />
    <QuickLink symbol="◷" title="Notifications" subtitle={data?`${data.unread} unread updates`:'Gym updates'} onPress={()=>onNavigate('notifications')} />
    {!!action.error&&<Button label="Retry dashboard" secondary onPress={()=>action.run(load)} />}
  </>;
  return <>
    <DashboardIntro eyebrow="Trainer workspace" title={`Hi, ${firstName}.`} subtitle="Your coaching overview." />
    <PhotoBanner photo="equipment" eyebrow="Coaching" title="Your trainees"
      subtitle={data?`${data.members.length} assigned trainee(s)`:'Manage assigned trainees'} action="View trainees" onPress={()=>onNavigate('trainees')} />
    <View style={styles.summaryRow}>
      <SummaryTile label="Trainees" value={data?data.members.length:'—'} />
      <SummaryTile label="Templates" value={data?data.templates.length:'—'} />
    </View>
    <Notice {...action} />
    {!!data?.members.length&&<Card title="Today's coaching">{data.members.map(t=><Text key={t.id} style={styles.body}>{t.name} · {t.today?'Training today':'No workout scheduled today'} · {t.missed_yesterday==null?'Activity private':t.missed_yesterday?'Yesterday needs follow-up':'No missed workout'}</Text>)}</Card>}
    <Text accessibilityRole="header" style={styles.sectionTitle}>Coaching tools</Text>
    <QuickLink symbol="▤" title="Plan templates" subtitle="Create reusable training schedules" onPress={()=>onNavigate('templates')} />
    <QuickLink symbol="⌖" title="Find jobs" subtitle="Explore trainer openings" onPress={()=>onNavigate('jobs')} />
    <QuickLink symbol="◎" title="My applications" subtitle="Track submitted applications" onPress={()=>onNavigate('applications')} />
  </>;
}

function BottomNavigation({ items, active, onSelect, onMore }) {
  const icons={home:'◷',workouts:'▤','workout-progress':'↗',gyms:'⌖',trainees:'◎',templates:'▤',jobs:'⌖','members-hub':'◎',requests:'▤',gym:'⌂'};
  return <View style={styles.bottomNav}>
    {items.map(([key,label])=><Pressable key={key} accessibilityRole="tab" accessibilityState={{selected:active===key}} onPress={()=>onSelect(key)} style={styles.bottomItem}>
      <View style={[styles.bottomIcon,active===key&&styles.bottomIconActive]}><Text style={[styles.bottomSymbol,active===key&&styles.bottomActiveText]}>{icons[key]||'◉'}</Text></View>
      <Text numberOfLines={1} style={[styles.bottomLabel,active===key&&styles.bottomActiveText]}>{label}</Text>
    </Pressable>)}
    <Pressable accessibilityRole="button" accessibilityLabel="More navigation options" onPress={onMore} style={styles.bottomItem}>
      <View style={styles.bottomIcon}><Text style={styles.bottomSymbol}>•••</Text></View><Text style={styles.bottomLabel}>More</Text>
    </Pressable>
  </View>;
}

function localDay() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()]
    .map(part => String(part).padStart(2, '0')).join('-');
}

function Field({ label, value, onChangeText, multiline, secureTextEntry=false, ...props }) {
  const [visible,setVisible]=useState(false);
  const input=<TextInput
    {...props}
    accessibilityLabel={label}
    value={value}
    onChangeText={onChangeText}
    multiline={multiline}
    secureTextEntry={secureTextEntry&&!visible}
    autoCapitalize={secureTextEntry?'none':props.autoCapitalize}
    autoCorrect={secureTextEntry?false:props.autoCorrect}
    placeholderTextColor={palette.muted}
    style={[styles.input,multiline&&styles.multiline,secureTextEntry&&styles.passwordInput]}
  />;
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{label}</Text>
      {secureTextEntry?<View style={styles.passwordRow}>
        {input}
        <Pressable accessibilityRole="button" accessibilityLabel={visible?'Hide password':'Show password'}
          accessibilityState={{selected:visible}} onPress={()=>setVisible(current=>!current)} style={styles.passwordToggle}>
          <View style={styles.eyeShape}><View style={styles.eyePupil} />{!visible&&<View style={styles.eyeSlash} />}</View>
          <Text style={styles.passwordToggleText}>{visible?'Hide':'Show'}</Text>
        </Pressable>
      </View>:input}
    </View>
  );
}

function TagEditor({label,values,onChange,placeholder='Add an item'}) {
  const [draft,setDraft]=useState('');
  function add(){const value=draft.trim();if(value&&!values.some(item=>item.toLowerCase()===value.toLowerCase()))onChange([...values,value]);setDraft('');}
  return <View style={styles.field}><Text style={styles.label}>{label}</Text><View style={styles.row}>
    {values.map((item,index)=><View key={item+index} style={styles.tag}><Text style={styles.tagText}>{item}</Text><Pressable accessibilityRole="button" accessibilityLabel={`Remove ${item}`} onPress={()=>onChange(values.filter((_,at)=>at!==index))}><Text style={styles.tagRemove}>×</Text></Pressable></View>)}
  </View><View style={styles.inlineInput}><TextInput accessibilityLabel={label} value={draft} onChangeText={setDraft} placeholder={placeholder} placeholderTextColor={palette.muted} onSubmitEditing={add} returnKeyType="done" style={[styles.input,{flex:1}]}/><Button label="Add" secondary onPress={add}/></View></View>;
}

function StringListEditor({label,values,onChange,placeholder='Enter a value'}) {
  return <View style={styles.field}><Text style={styles.label}>{label}</Text>{values.map((value,index)=><View key={index} style={styles.inlineInput}>
    <TextInput accessibilityLabel={`${label} ${index+1}`} value={value} onChangeText={text=>onChange(values.map((item,at)=>at===index?text:item))} placeholder={placeholder} placeholderTextColor={palette.muted} style={[styles.input,{flex:1}]}/>
    <Pressable accessibilityRole="button" accessibilityLabel={`Remove ${label} ${index+1}`} onPress={()=>onChange(values.filter((_,at)=>at!==index))} style={styles.iconButton}><Text style={styles.iconText}>−</Text></Pressable>
  </View>)}<Button label="Add item" secondary onPress={()=>onChange([...values,''])}/></View>;
}

function normalizeSchedule(schedule) {
  const source=schedule&&typeof schedule==='object'&&!Array.isArray(schedule)?schedule:{};
  const days=Object.entries(source).map(([name,detail])=>{
    const value=detail&&typeof detail==='object'&&!Array.isArray(detail)?detail:{workout:detail};
    const workout=Array.isArray(value.workout)?value.workout:value.workout?[value.workout]:[];
    const diet=Array.isArray(value.diet)?value.diet:value.diet?[value.diet]:[];
    return [name,{workout:workout.map(item=>typeof item==='string'?{exercise:item,sets:3,reps:10,weight:'',duration:'',kind:'weighted',notes:''}:{exercise:item.exercise||item.name||'',sets:item.sets??3,reps:item.reps??10,weight:item.weight??'',duration:item.duration??'',kind:item.kind||'weighted',notes:item.notes||item.instructions||''}),diet:diet.map(item=>typeof item==='string'?{meal:item,foods:[item],quantity:'',notes:''}:{meal:item.meal||item.meal_type||item.type||'',foods:Array.isArray(item.foods)?item.foods:item.food?[String(item.food)]:Array.isArray(item.items)?item.items:[],quantity:item.quantity||'',notes:item.notes||item.instructions||''}),rest_day:!!value.rest_day}];
  });
  return Object.fromEntries(days.length?days:[['Day 1',{workout:[],diet:[],rest_day:false}]]);
}

function serializeSchedule(schedule) {
  return Object.fromEntries(Object.entries(normalizeSchedule(schedule)).map(([day,detail])=>[day,{
    rest_day:detail.rest_day,
    workout:detail.workout.map(item=>({exercise:item.exercise.trim(),kind:item.kind,sets:Number(item.sets)||0,reps:Number(item.reps)||0,
      weight:item.kind==='bodyweight'?null:item.weight===''?null:Number(item.weight),duration:item.duration===''?null:Number(item.duration),notes:(item.notes||'').trim()})).filter(item=>item.exercise),
    diet:detail.diet.map(item=>({meal:item.meal.trim(),foods:(item.foods||[]).map(value=>value.trim()).filter(Boolean),quantity:(item.quantity||'').trim(),notes:(item.notes||'').trim()})).filter(item=>item.meal||item.foods.length),
  }]));
}

function ScheduleEditor({value,onChange}) {
  const days=Object.entries(normalizeSchedule(value));
  function update(day,change){onChange({...normalizeSchedule(value),[day]:{...normalizeSchedule(value)[day],...change}});}
  return <View style={styles.field}><Text style={styles.label}>Weekly workout and diet schedule</Text>
    {days.map(([day,detail],dayIndex)=><View key={day} style={styles.scheduleDay}><View style={styles.row}><Text style={[styles.label,{flex:1}]}>{day}</Text><Button label={detail.rest_day?'Rest day':'Training day'} secondary={!detail.rest_day} onPress={()=>update(day,{rest_day:!detail.rest_day})}/><Pressable accessibilityRole="button" accessibilityLabel={`Remove ${day}`} style={styles.iconButton} onPress={()=>onChange(Object.fromEntries(days.filter(([name])=>name!==day)))}><Text style={styles.iconText}>×</Text></Pressable></View>
      {!detail.rest_day&&<><Text style={styles.label}>Workout</Text>{detail.workout.map((item,index)=><View key={index} style={styles.record}>
        <Field label="Exercise" value={item.exercise} onChangeText={exercise=>update(day,{workout:detail.workout.map((entry,at)=>at===index?{...entry,exercise}:entry)})}/>
        <View style={styles.row}>{[['weighted','Weights'],['bodyweight','Bodyweight'],['duration','Timed']].map(([kind,title])=><Button key={kind} label={title} secondary={item.kind!==kind} onPress={()=>update(day,{workout:detail.workout.map((entry,at)=>at===index?{...entry,kind}:entry)})}/>)}</View>
        {item.kind==='duration'?<Field label="Duration (minutes)" value={String(item.duration||'')} onChangeText={duration=>update(day,{workout:detail.workout.map((entry,at)=>at===index?{...entry,duration}:entry)})} keyboardType="decimal-pad"/>:<View style={styles.row}><Field label="Sets" value={String(item.sets??'')} onChangeText={sets=>update(day,{workout:detail.workout.map((entry,at)=>at===index?{...entry,sets}:entry)})} keyboardType="number-pad"/><Field label="Repetitions" value={String(item.reps??'')} onChangeText={reps=>update(day,{workout:detail.workout.map((entry,at)=>at===index?{...entry,reps}:entry)})} keyboardType="number-pad"/>{item.kind!=='bodyweight'&&<Field label="Target weight (kg)" value={String(item.weight||'')} onChangeText={weight=>update(day,{workout:detail.workout.map((entry,at)=>at===index?{...entry,weight}:entry)})} keyboardType="decimal-pad"/>}</View>}
        <Field label="Notes" value={item.notes||''} onChangeText={notes=>update(day,{workout:detail.workout.map((entry,at)=>at===index?{...entry,notes}:entry)})}/><Button label="Remove exercise" secondary onPress={()=>update(day,{workout:detail.workout.filter((_,at)=>at!==index)})}/>
      </View>)}<Button label="Add exercise" secondary onPress={()=>update(day,{workout:[...detail.workout,{exercise:'',sets:3,reps:10,weight:'',duration:'',kind:'weighted'}]})}/>
        <Text style={styles.label}>Meals</Text>{detail.diet.map((item,index)=><View key={index} style={styles.record}><Field label="Meal" value={item.meal} onChangeText={meal=>update(day,{diet:detail.diet.map((entry,at)=>at===index?{...entry,meal}:entry)})}/>
          <StringListEditor label="Foods" values={item.foods||[]} onChange={foods=>update(day,{diet:detail.diet.map((entry,at)=>at===index?{...entry,foods}:entry)})} placeholder="Add food"/>
          <Field label="Serving or quantity" value={item.quantity||''} onChangeText={quantity=>update(day,{diet:detail.diet.map((entry,at)=>at===index?{...entry,quantity}:entry)})}/><Field label="Meal notes" value={item.notes||''} onChangeText={notes=>update(day,{diet:detail.diet.map((entry,at)=>at===index?{...entry,notes}:entry)})}/><Button label="Remove meal" secondary onPress={()=>update(day,{diet:detail.diet.filter((_,at)=>at!==index)})}/></View>)}<Button label="Add meal" secondary onPress={()=>update(day,{diet:[...detail.diet,{meal:'',foods:[],quantity:'',notes:''}]})}/>
      </>}
    </View>)}
    <Button label="Add day" secondary onPress={()=>{const current=normalizeSchedule(value);let n=Object.keys(current).length+1;while(current[`Day ${n}`])n++;onChange({...current,[`Day ${n}`]:{workout:[],diet:[],rest_day:false}});}}/>
  </View>;
}

function LocationPicker({value,onChange,request,label='Search an address or city',showAddressFields=false}) {
  const [query,setQuery]=useState('');const [error,setError]=useState('');const [busy,setBusy]=useState(false);
  const center=value?.latitude!=null?{latitude:value.latitude,longitude:value.longitude}:{latitude:20.5937,longitude:78.9629};
  function addressText(place) {
    const city=place.city||place.subregion||place.district||'';
    return {address:place.formattedAddress||[place.name,place.street,place.streetNumber,city,place.region,place.postalCode,place.country].filter(Boolean).join(', '),city,state:place.region||'',postal_code:place.postalCode||''};
  }
  async function reverse(latitude,longitude) {
    const places=await Location.reverseGeocodeAsync({latitude,longitude});
    const location=places[0]?addressText(places[0]):{address:`${latitude.toFixed(6)}, ${longitude.toFixed(6)}`,city:'',state:'',postal_code:''};
    onChange({latitude,longitude,...location});
  }
  async function search() {
    if(!query.trim())return;setBusy(true);setError('');
    try { const matches=request?await request('/geocode?query='+encodeURIComponent(query.trim())):await Location.geocodeAsync(query.trim());if(!matches.length)throw new Error('No matching location found.');const found=matches[0];if(found.address)onChange(found);else await reverse(found.latitude,found.longitude); }
    catch(e){setError(e.message||'Map search is unavailable. Move the marker to select a location.');}finally{setBusy(false);}
  }
  async function useCurrent() {
    setBusy(true);setError('');
    try { const permission=await Location.requestForegroundPermissionsAsync();if(permission.status!=='granted')throw new Error('Location permission was denied. Search for an address or select it on the map.');const current=await Location.getCurrentPositionAsync({accuracy:Location.Accuracy.Balanced});await reverse(current.coords.latitude,current.coords.longitude); }
    catch(e){setError(e.message||'Current location is unavailable. Select a location on the map.');}finally{setBusy(false);}
  }
  async function select(latitude,longitude){setError('');try{await reverse(latitude,longitude);}catch{onChange({latitude,longitude,address:`${latitude.toFixed(6)}, ${longitude.toFixed(6)}`,city:'',state:'',postal_code:''});}}
  return <View style={styles.field}>
    <Field label={label} value={query} onChangeText={setQuery} placeholder="Search for a street, area, or city" />
    <View style={styles.row}><Button label="Search" onPress={search} disabled={busy||!query.trim()} /><Button label="Use current location" secondary onPress={useCurrent} disabled={busy} /></View>
    <MapView style={styles.map} initialRegion={{...center,latitudeDelta:0.08,longitudeDelta:0.08}} region={{...center,latitudeDelta:0.08,longitudeDelta:0.08}} onPress={event=>select(event.nativeEvent.coordinate.latitude,event.nativeEvent.coordinate.longitude)}>
      {value?.latitude!=null&&<Marker coordinate={{latitude:value.latitude,longitude:value.longitude}} draggable onDragEnd={event=>select(event.nativeEvent.coordinate.latitude,event.nativeEvent.coordinate.longitude)} />}
    </MapView>
    <Text style={styles.body}>Tap the map or move the marker to choose a point. Address search © OpenStreetMap contributors.</Text>
    {!!value?.address&&<Text style={styles.label}>Selected · {value.address}</Text>}
    {!!error&&<Text accessibilityRole="alert" style={styles.error}>{error}</Text>}
    {showAddressFields&&<><Field label="Full address" value={value?.address||''} onChangeText={address=>onChange({...value,address})} /><Field label="City" value={value?.city||''} onChangeText={city=>onChange({...value,city})} /><Field label="State" value={value?.state||''} onChangeText={state=>onChange({...value,state})} /><Field label="Postal code" value={value?.postal_code||''} onChangeText={postal_code=>onChange({...value,postal_code})} /></>}
  </View>;
}

function Button({ label, onPress, secondary = false, disabled = false }) {
  return (
    <Pressable
      accessibilityRole="button"
      disabled={disabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.button, secondary && styles.secondary, (pressed || disabled) && styles.dim,
      ]}
    >
      <Text style={[styles.buttonText, secondary && styles.secondaryText]}>{label}</Text>
    </Pressable>
  );
}

function NavigationDrawer({visible,onClose,items,active,onSelect}) {
  const [width,setWidth]=useState(360);const translate=React.useRef(new Animated.Value(-400)).current;
  useEffect(()=>{if(visible){translate.setValue(-width);Animated.timing(translate,{toValue:0,duration:220,useNativeDriver:true}).start();}},[visible,width]);
  const responder=React.useMemo(()=>require('react-native').PanResponder.create({
    onStartShouldSetPanResponder:()=>false,
    onMoveShouldSetPanResponder:(_,gesture)=>gesture.dx < -8,
    onPanResponderMove:(_,gesture)=>translate.setValue(Math.max(-width,Math.min(0,gesture.dx))),
    onPanResponderRelease:(_,gesture)=>{if(gesture.dx < -70)onClose();else Animated.spring(translate,{toValue:0,useNativeDriver:true}).start();},
  }),[width,onClose]);
  return <Modal transparent visible={visible} animationType="fade" statusBarTranslucent onRequestClose={onClose}>
    <View style={styles.drawerRoot} onLayout={event=>setWidth(Math.round(event.nativeEvent.layout.width*0.78))}>
      <Pressable accessibilityLabel="Close navigation drawer" style={styles.drawerShade} onPress={onClose}/>
      <Animated.View style={[styles.drawer,{width:Math.min(360,width),transform:[{translateX:translate}]}]} {...responder.panHandlers}>
        <Text style={styles.drawerTitle}>Gym Mate</Text><Text style={styles.drawerSubtitle}>Navigation</Text>
        <ScrollView showsVerticalScrollIndicator={false} contentContainerStyle={styles.drawerItems}>
          {items.map(([key,label])=><Pressable key={key} accessibilityRole="button" accessibilityState={{selected:active===key}} onPress={()=>onSelect(key)} style={[styles.drawerItem,active===key&&styles.drawerItemActive]}>
            <Text style={[styles.drawerItemText,active===key&&styles.drawerItemTextActive]}>{label}</Text></Pressable>)}
        </ScrollView>
      </Animated.View>
    </View>
  </Modal>;
}

function Card({ title, children }) {
  return (
    <View style={styles.card}>
      <Text accessibilityRole="header" style={styles.cardTitle}>{title}</Text>
      {children}
    </View>
  );
}

function Notice({ error, message, busy }) {
  return (
    <>
      {busy && <ActivityIndicator color={palette.accent} accessibilityLabel="Loading" />}
      {!!error && <Text accessibilityRole="alert" style={styles.error}>{error}</Text>}
      {!!message && <Text accessibilityLiveRegion="polite" style={styles.label}>{message}</Text>}
    </>
  );
}

function Login({ request, variant, onLogin }) {
  const [mode,setMode]=useState('login');
  const [name,setName]=useState('');const [gym,setGym]=useState('');const [location,setLocation]=useState(null);
  const [email,setEmail]=useState('');const [password,setPassword]=useState('');const [code,setCode]=useState('');
  const [challenge,setChallenge]=useState('');
  const [owner,setOwner]=useState(false);const [review,setReview]=useState(null);const [accepted,setAccepted]=useState(false);
  const action=useAction();
  function change(next){setMode(next);setPassword('');setCode('');setReview(null);setAccepted(false);}
  function submit(){action.run(async()=>{
    if(mode==='login'){
      const session=await request('/login','POST',{email:email.trim(),password},null);
      if(session.mfa_required){setChallenge(session.challenge);setPassword('');setCode('');setMode('mfa');return;}
      const allowed=variant==='trainer'?['owner','trainer','receptionist']:['trainee'];
      if(!allowed.includes(session.user.role)){await request('/logout','POST',undefined,session.token);throw new Error('Open the other Gym Mate app for this account.');}
      onLogin(session);
    } else if(mode==='mfa'){
      const session=await request('/auth/mfa/login','POST',{challenge,code:code.trim()},null);
      setChallenge('');setCode('');
      if(variant!=='trainer'){await request('/logout','POST',undefined,session.token);throw new Error('Open the owner and trainer app for this account.');}
      onLogin(session);
    } else if(mode==='register'){
      if(owner&&(!location?.address||!location?.city||location.latitude==null||location.longitude==null))throw new Error('Select a gym location.');
      await request('/auth/register/start','POST',{email:email.trim(),name,role:owner?'owner':variant,gym:owner?{...location,gym_name:gym}:{}},null);
      change('verify');
    } else if(mode==='verify'){
      const session=await request('/auth/register/complete','POST',{token:code.trim(),password},null);
      const allowed=variant==='trainer'?['owner','trainer','receptionist']:['trainee'];
      if(!allowed.includes(session.user.role)){await request('/logout','POST',undefined,session.token);throw new Error('Open the other Gym Mate app for this account.');}
      onLogin(session);
    } else if(mode==='forgot'||mode==='legacy'){
      await request(mode==='forgot'?'/auth/forgot-password':'/auth/verify-existing','POST',{email:email.trim()},null);
      change(mode==='forgot'?'reset':'verify');
    } else if(mode==='reset'){
      await request('/auth/reset-password','POST',{token:code.trim(),password},null);
      change('login');
    } else if(mode==='invite'){
      const result=await request('/auth/invitation/inspect','POST',{token:code.trim()},null);
      if((variant==='trainer'&&!['trainer','receptionist'].includes(result.role))||(variant==='trainee'&&result.role!=='trainee'))throw new Error('Open the other Gym Mate app for this invitation.');
      setReview(result);
    } else if(mode==='inviteComplete'){
      if(!accepted)throw new Error('Review and accept the invitation first.');
      onLogin(await request('/auth/invitation/complete','POST',{token:code.trim(),name,password},null));
    }
  });}
  const titles={login:'Sign in',mfa:'Verify authenticator',register:owner?'Register your gym':'Create your account',verify:'Verify email',forgot:'Forgot password',legacy:'Verify existing account',reset:'Reset password',invite:'Accept invitation',inviteComplete:'Set up your account'};
  return <Card title={titles[mode]}>
    {mode==='register'&&variant==='trainer'&&<View style={styles.row}>
      <Button label="Trainer account" secondary={owner} onPress={()=>setOwner(false)}/>
      <Button label="Gym owner" secondary={!owner} onPress={()=>setOwner(true)}/></View>}
    {(mode==='register'||mode==='inviteComplete')&&<Field label="Full name" value={name} onChangeText={setName}/>}
    {mode==='register'&&owner&&<><Field label="Gym name" value={gym} onChangeText={setGym}/>
      <LocationPicker value={location} onChange={setLocation} showAddressFields/></>}
    {['login','register','forgot','legacy'].includes(mode)&&<Field label="Email" value={email} onChangeText={setEmail} autoCapitalize="none" keyboardType="email-address" autoComplete="email"/>}
    {['verify','reset','invite','inviteComplete'].includes(mode)&&<><Text style={styles.body}>Copy the code from your email.</Text>
      <Field label="Email code" value={code} onChangeText={setCode} autoCapitalize="none" autoCorrect={false}/></>}
    {mode==='mfa'&&<Field label="Authenticator code" value={code} onChangeText={setCode} keyboardType="number-pad"/>}
    {['login','verify','reset','inviteComplete'].includes(mode)&&<Field label={mode==='login'?'Password':'New password (12 characters minimum)'} value={password} onChangeText={setPassword} secureTextEntry/>}
    {mode==='invite'&&review&&<><Text style={styles.label}>{review.gym_name} · {review.role}</Text>
      {!!review.membership&&<Text style={styles.body}>{review.membership.name} · {review.membership.duration_days} days · {review.membership.price}</Text>}
      <Text style={styles.body}>Joining connects your account to this gym and assigns its selected onboarding forms.</Text>
      <Button label={accepted?'✓ Invitation accepted':'Accept these invitation details'} secondary={!accepted} onPress={()=>{setAccepted(true);setMode('inviteComplete');}}/></>}
    {mode==='reset'&&<Text style={styles.body}>If an account exists, reset instructions were sent to its email.</Text>}
    {mode==='verify'&&<Text style={styles.body}>Check your email for the verification code. Set your own password to finish.</Text>}
    <Notice {...action}/>
    {!(mode==='invite'&&review)&&<Button label={{login:'Sign in',mfa:'Verify and sign in',register:'Send verification email',verify:'Verify and continue',forgot:'Send reset instructions',legacy:'Send verification instructions',reset:'Change password',invite:'Review invitation',inviteComplete:'Create account'}[mode]}
      disabled={action.busy} onPress={submit}/>}
    {mode==='login'?<>
      <Button label="Create account" secondary onPress={()=>change('register')}/>
      <Button label="Forgot password" secondary onPress={()=>change('forgot')}/>
      <Button label="Accept invitation" secondary onPress={()=>change('invite')}/>
      <Button label="Verify an existing account" secondary onPress={()=>change('legacy')}/>
    </>:<Button label="Back to sign in" secondary onPress={()=>change('login')}/>}
  </Card>;
}

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  async function run(action, success = '') {
    setBusy(true);
    setError('');
    setMessage('');
    try {
      await action();
      setMessage(success);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return { busy, error, message, run };
}

function RosterList({items,children}) {
  const [search,setSearch]=useState('');const [page,setPage]=useState(0);const [sort,setSort]=useState('name');const [unassigned,setUnassigned]=useState(false);
  const filtered=items.filter(m=>(m.name+' '+m.email+' '+(m.member_code||'')).toLowerCase().includes(search.toLowerCase())).filter(m=>!unassigned||m.role==='trainee'&&!m.trainer_id)
    .sort((a,b)=>sort==='name'?a.name.localeCompare(b.name):b.name.localeCompare(a.name));
  const size=25, pages=Math.max(1,Math.ceil(filtered.length/size)), current=Math.min(page,pages-1);
  return <><Field label="Search members" value={search} onChangeText={v=>{setSearch(v);setPage(0);}}/>
    <View style={styles.row}><Button label={sort==='name'?'Name A–Z':'Name Z–A'} secondary onPress={()=>setSort(v=>v==='name'?'reverse':'name')}/>
      {items.some(m=>m.role==='trainee')&&<Button label={unassigned?'Unassigned only':'All members'} secondary onPress={()=>{setUnassigned(v=>!v);setPage(0);}}/>}</View>
    <Text style={styles.body}>{filtered.length} members</Text>
    {filtered.slice(current*size,(current+1)*size).map(children)}
    {pages>1&&<View style={styles.row}><Button label="Previous" secondary disabled={!current} onPress={()=>setPage(current-1)}/>
      <Text style={styles.label}>{current+1} / {pages}</Text><Button label="Next" secondary disabled={current>=pages-1} onPress={()=>setPage(current+1)}/></View>}
  </>;
}

function MemberList({ request, owner }) {
  const [members, setMembers] = useState([]);
  const [selected, setSelected] = useState(null);
  const action = useAction();
  const load = () => request('/members').then(setMembers);

  useEffect(() => { action.run(load); }, [request]);

  if (selected) {
    return (
      <>
                <Button label="Back to trainees" secondary onPress={() => setSelected(null)} />
        <Text style={styles.heading}>{selected.name}</Text>
        {!!selected.details && <Text style={styles.body}>{selected.details}</Text>}
        <DailyPlan request={request} traineeId={selected.id} trainer />
        <TemplateAssigner request={request} traineeId={selected.id} />
        <CoachingMessages request={request} traineeId={selected.id}/>
        <SharedForms request={request} traineeId={selected.id}/>
        <History request={request} traineeId={selected.id} />
        <WorkoutTracker request={request} traineeId={selected.id} readOnly />
        <WorkoutAnalytics request={request} traineeId={selected.id} readOnly />
      </>
    );
  }

  return (
    <>
      <Text style={styles.heading}>{owner ? 'Gym roster' : 'Your trainees'}</Text>
      <Notice {...action} />
      <Button label="Refresh roster" secondary disabled={action.busy} onPress={() => action.run(load)} />
      {owner && <MemberForm request={request} trainers={members.filter(person => person.role === 'trainer')}
        onAdded={member => setMembers(current => [...current, member])} />}
      {members.length === 0 && !action.busy && <Text style={styles.body}>No profiles to show yet.</Text>}
      <RosterList items={members}>{member => (
        <Card key={member.id} title={member.name}>
          <Text style={styles.body}>{member.email}</Text>
          {!!member.details && <Text style={styles.body}>{member.details}</Text>}
          {owner ? (
            <Text style={styles.label}>
              {member.role === 'trainer' ? 'Trainer'
                : 'Trainee · ' + (members.find(person => person.id === member.trainer_id)?.name ?? 'Unassigned')}
            </Text>
          ) : <Button label="Open trainee" onPress={() => setSelected(member)} secondary />}
        </Card>
      )}</RosterList>
    </>
  );
}

function MemberForm({ request, trainers, onAdded }) {
  const [role,setRole]=useState('trainer');const [email,setEmail]=useState('');const [trainerId,setTrainerId]=useState(null);
  const [forms,setForms]=useState([]);const [memberships,setMemberships]=useState([]);
  const [formIds,setFormIds]=useState([]);const [membershipId,setMembershipId]=useState(null);
  const action=useAction();
  useEffect(()=>{action.run(()=>Promise.all([request('/forms'),request('/memberships')]).then(([f,m])=>{setForms(f);setMemberships(m);}));},[request]);
  return <Card title="Invite a member">
    <Text style={styles.body}>The recipient sets their own password and accepts the invitation by email.</Text>
    <View style={styles.row}>{['trainer','trainee','receptionist'].map(option=><Button key={option} label={option[0].toUpperCase()+option.slice(1)} secondary={role!==option} onPress={()=>{setRole(option);setFormIds([]);setTrainerId(null);setMembershipId(null);}}/>)}</View>
    <Field label="Member email" value={email} onChangeText={setEmail} keyboardType="email-address" autoCapitalize="none"/>
    <Text style={styles.label}>Onboarding forms · select in order</Text>
    <View style={styles.row}>{forms.filter(f=>f.role===role&&!f.archived).map(f=><Button key={f.id} label={f.name+(formIds.includes(f.id)?' · '+(formIds.indexOf(f.id)+1):'')} secondary={!formIds.includes(f.id)} onPress={()=>setFormIds(old=>old.includes(f.id)?old.filter(id=>id!==f.id):[...old,f.id])}/>)}</View>
    {role==='trainee'&&<>
      <Text style={styles.label}>Trainer</Text><View style={styles.row}><Button label="Unassigned" secondary={!!trainerId} onPress={()=>setTrainerId(null)}/>{trainers.map(t=><Button key={t.id} label={t.name} secondary={trainerId!==t.id} onPress={()=>setTrainerId(t.id)}/>)}</View>
      <Text style={styles.label}>Membership</Text><View style={styles.row}><Button label="None" secondary={!!membershipId} onPress={()=>setMembershipId(null)}/>{memberships.filter(m=>m.active).map(m=><Button key={m.id} label={m.name+' · '+m.price} secondary={membershipId!==m.id} onPress={()=>setMembershipId(m.id)}/>)}</View>
    </>}
    <Notice {...action}/><Button label="Send invitation" disabled={action.busy||!email.trim()} onPress={()=>action.run(async()=>{
      await request('/members/invite','POST',{email:email.trim(),role,trainer_id:trainerId,membership_id:membershipId,form_ids:formIds});
      setEmail('');setFormIds([]);setTrainerId(null);setMembershipId(null);
    },'Invitation sent.')}/>
  </Card>;
}

function OwnerInvites({request}) {
  const [items,setItems]=useState([]);const action=useAction();
  const load=()=>request('/owner/invites').then(setItems);
  useEffect(()=>{action.run(load);},[request]);
  return <Card title="Member invitations"><Notice {...action}/>
    <Button label="Refresh invitations" secondary onPress={()=>action.run(load)}/>
    {!items.length&&<Text style={styles.body}>No invitations yet.</Text>}
    {items.map(item=><View key={item.id} style={styles.record}><Text style={styles.label}>{item.email} · {item.role}</Text>
      <Text style={styles.body}>{item.status==='pending'&&item.expires*1000<Date.now()?'Expired':item.status}</Text>
      {item.status==='pending'&&<View style={styles.row}><Button label="Resend" secondary disabled={action.busy} onPress={()=>action.run(async()=>{await request('/owner/invites/'+item.id+'/resend','POST');await load();},'Invitation resent.')}/>
        <Button label="Revoke" secondary disabled={action.busy} onPress={()=>action.run(async()=>{await request('/owner/invites/'+item.id,'DELETE');await load();},'Invitation revoked.')}/></View>}
    </View>)}
  </Card>;
}

function OwnerDashboard({ request, page, setPage }) {
  const [members, setMembers] = useState([]);
  const [membershipPlans, setMembershipPlans] = useState([]);
  const [editingMember,setEditingMember]=useState(null);
  const action = useAction();
  const load = () => Promise.all([request('/members'), request('/memberships')]).then(([items, plans]) => {
    setMembers(items); setMembershipPlans(plans);
  });
  useEffect(() => { action.run(load); }, [request]);
  const trainers = members.filter(member => member.role === 'trainer');
  const trainees = members.filter(member => member.role === 'trainee');
  const title = { trainers: 'Trainers', trainees: 'Trainees', profiles: 'Create profile', forms: 'Form builder', memberships: 'Gym memberships', ads: 'Trainer job listings', requests: 'Requests', notifications:'Gym notifications', gym: 'Gym profile' }[page];

  return <>
    <Text style={styles.heading}>{title}</Text>
    {page === 'trainers' || page === 'trainees' ? <>
      <Notice {...action} />
      <Button label="Refresh list" secondary disabled={action.busy} onPress={() => action.run(load)} />
      <RosterList key={page} items={page === 'trainers' ? trainers : trainees}>{member => <Card key={member.id} title={member.name}>
        <Text style={styles.label}>{member.member_code || (member.role === 'trainer' ? 'TR' : 'CL') + String(member.id).padStart(6, '0')}</Text>
        <Text style={styles.body}>{member.email}</Text>
        {!!member.details && <Text style={styles.body}>{member.details}</Text>}
        {member.role === 'trainee' && <Text style={styles.label}>Trainer · {trainers.find(t => t.id === member.trainer_id)?.name || 'Unassigned'}</Text>}
        {member.role === 'trainee' && member.membership_id && <Text style={styles.body}>{membershipPlans.find(plan => plan.id === member.membership_id)?.name || 'Membership'}{member.membership_start ? ' · ' + member.membership_start : ''}{member.membership_end ? ' to ' + member.membership_end : ''}</Text>}
        {member.role==='trainee'&&<Text style={[styles.label,{alignSelf:'flex-start',paddingHorizontal:10,paddingVertical:4,borderRadius:8,
          backgroundColor:member.membership_status==='active'?'#17543E':member.membership_status==='expired'?'#702F37':'#493D59'}]}>
          {({active:'Active',expired:'Expired',scheduled:'Scheduled',none:'No membership'})[member.membership_status]||'No membership'}</Text>}
        {member.form_id && <Text style={styles.body}>First-login form: {member.form_complete ? 'complete' : 'pending'}</Text>}
        {member.forms?.map(form=><View key={form.id} style={styles.record}>
          <Text style={styles.label}>{form.name} · {form.submitted?'Complete':'Pending'}</Text>
          {form.answers&&Object.entries(form.answers).map(([id,value])=><Text key={id} style={styles.body}>
            {form.fields?.find(f=>f.id===id)?.label||id} · {Array.isArray(value)?value.join(', '):String(value??'')}</Text>)}
        </View>)}
        <Pressable accessibilityRole="button" accessibilityLabel={`Manage ${member.name}`} onPress={()=>setEditingMember(member)} style={styles.overflowButton}><Text style={styles.overflowText}>⋯</Text></Pressable>
      </Card>}</RosterList>
      {(page === 'trainers' ? trainers : trainees).length === 0 && !action.busy && <Text style={styles.body}>No {page} yet. Use Add member to create the first profile.</Text>}
    </> : page === 'gym' ? <GymProfileManager request={request} /> : page === 'notifications' ? <NotificationsPanel request={request}/> : page === 'ads' ? <OwnerAds request={request} /> : page === 'requests' ? <OwnerRequests request={request} /> : page === 'profiles' ? <><MemberForm request={request} trainers={trainers}/><OwnerInvites request={request}/></> : page === 'forms' ? <FormBuilder request={request} /> : <MembershipBuilder request={request} />}
    <MemberEditor request={request} member={editingMember} trainers={trainers} memberships={membershipPlans} onClose={()=>setEditingMember(null)}
      onSaved={updated=>{setMembers(current=>current.map(item=>item.id===updated.id?{...item,...updated}:item));setEditingMember(null);}}
      onRemoved={id=>{setMembers(current=>current.filter(item=>item.id!==id));setEditingMember(null);}} />
  </>;
}

function MemberEditor({request,member,trainers,memberships,onClose,onSaved,onRemoved}) {
  const [enrollments,setEnrollments]=useState([]);
  const [name,setName]=useState('');const [details,setDetails]=useState('');const [trainerId,setTrainerId]=useState(null);const [membershipId,setMembershipId]=useState(null);const action=useAction();
  useEffect(()=>{if(member){setName(member.name);setDetails(member.details||'');setTrainerId(member.trainer_id||null);setMembershipId(member.membership_id||null);}},[member?.id]);
  const loadEnrollments=()=>member?request('/members/'+member.id).then(r=>setEnrollments(r.membership_history||[])):Promise.resolve();
  useEffect(()=>{if(member)action.run(loadEnrollments);else setEnrollments([]);},[member?.id]);
  if(!member)return null;
  const save=()=>action.run(async()=>{const updated=await request(`/members/${member.id}`,'PUT',{name,details,trainer_id:member.role==='trainee'?trainerId:null,membership_id:member.role==='trainee'?(member.membership_id||null):null});onSaved(updated);},'Member updated.');
  return <Modal transparent visible animationType="slide" onRequestClose={onClose}>
    <View style={styles.sheetShade}><Pressable style={StyleSheet.absoluteFill} accessibilityLabel="Close member editor" onPress={onClose}/>
      <View style={styles.sheet}><ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.sheetContent}>
        <Text style={styles.cardTitle}>Manage {member.name}</Text><Text style={styles.body}>{member.role} · {member.email}</Text>
        <Field label="Full name" value={name} onChangeText={setName}/><Field label="Profile details" value={details} onChangeText={setDetails} multiline/>
        {member.role==='trainee'&&<><Text style={styles.label}>Assigned trainer</Text><View style={styles.row}><Button label="Unassigned" secondary={!trainerId} onPress={()=>setTrainerId(null)}/>{trainers.map(person=><Button key={person.id} label={person.name+(trainerId===person.id?' · selected':'')} secondary={trainerId!==person.id} onPress={()=>setTrainerId(person.id)}/>)}</View>
          <Text style={styles.label}>Membership plan</Text><View style={styles.row}><Button label="No plan" secondary={!membershipId} onPress={()=>setMembershipId(null)}/>{memberships.filter(plan=>plan.active).map(plan=><Button key={plan.id} label={`${plan.name} · ${plan.price}`+(membershipId===plan.id?' · selected':'')} secondary={membershipId!==plan.id} onPress={()=>setMembershipId(plan.id)}/>)}</View></>}
        {member.role==='trainee'&&enrollments.map(e=><View key={e.id} style={styles.record}>
          <Text style={styles.label}>{e.plan_name} · {e.start_date} to {e.end_date}</Text>
          <Text style={styles.body}>Payment record · {e.payment_status}</Text>
          {!e.gateway_payment&&<View style={styles.row}>{['unpaid','paid'].map(status=><Button key={status} label={'Mark '+status} secondary disabled={action.busy||e.payment_status===status} onPress={()=>action.run(async()=>{
            await request('/owner/enrollments/'+e.id+'/payment-status','PUT',{status});await loadEnrollments();
          },'Payment status recorded.')}/>)}</View>}</View>)}
        {member.role==='trainee'&&membershipId&&<Button label="Send membership offer" secondary disabled={action.busy} onPress={()=>Alert.alert('Send membership offer?','The trainee must accept the plan or renewal before it is recorded.',[
          {text:'Cancel',style:'cancel'},{text:'Send',onPress:()=>action.run(async()=>{await request('/owner/members/'+member.id+'/membership-offer','POST',{membership_id:membershipId});},'Offer sent.')}])}/>}
        <Notice {...action}/><Button label="Save changes" disabled={action.busy||!name.trim()} onPress={save}/>
        <Button label="Remove from gym" secondary disabled={action.busy} onPress={()=>Alert.alert('Remove this member?','Their account and training history will be retained; gym access will be removed.',[
          {text:'Cancel',style:'cancel'},{text:'Remove',style:'destructive',onPress:()=>action.run(async()=>{await request(`/members/${member.id}`,'DELETE');onRemoved(member.id);},'Member removed from the gym.')},
        ])}/>
        <Button label="Cancel" secondary onPress={onClose}/>
      </ScrollView></View>
    </View>
  </Modal>;
}

function FormBuilder({ request }) {
  const [name, setName] = useState('');
  const [description,setDescription]=useState('');
  const [editingForm,setEditingForm]=useState(null);
  const [editingField,setEditingField]=useState(null);
  const [role, setRole] = useState('trainee');
  const [fields, setFields] = useState([]);
  const [label, setLabel] = useState('');
  const [type, setType] = useState('text');
  const [required, setRequired] = useState(true);
  const [options, setOptions] = useState([]);
  const [forms, setForms] = useState([]);
  const action = useAction();
  const load = () => request('/forms').then(setForms);
  useEffect(() => { action.run(load); }, [request]);
  function addField() {
    if (!label.trim()) return;
    const field={id:editingField||'field_'+Date.now().toString(36),label:label.trim(),type,required,
      options:['choice','multichoice'].includes(type)?options:[],placeholder:''};
    setFields(items=>editingField?items.map(item=>item.id===editingField?field:item):[...items,field]);
    setLabel(''); setOptions([]);setEditingField(null);
  }
  return <>
    <Card title={editingForm?'Edit form · new version':'Create a first-login form'}>
      <Text style={styles.body}>Choose who completes the form, add fields, and mark required answers. Assign the saved form when creating a member.</Text>
      <Field label="Form name" value={name} onChangeText={setName} placeholder="e.g. Training profile" />
      <Field label="Description" value={description} onChangeText={setDescription} multiline />
      <View style={styles.row}>{['trainer', 'trainee'].map(value => <Button key={value} label={value === 'trainer' ? 'For trainers' : 'For trainees'} secondary={role !== value} onPress={() => setRole(value)} />)}</View>
      <Field label="Question or detail label" value={label} onChangeText={setLabel} placeholder="e.g. Emergency contact" />
      <Text style={styles.label}>Answer type</Text>
      <View style={styles.row}>{[['text','Short answer'],['textarea','Long answer'],['number','Number'],['date','Date'],['choice','Choose one'],['multichoice','Choose many']].map(([value,title]) => <Button key={value} label={title} secondary={type !== value} onPress={() => setType(value)} />)}</View>
      {['choice','multichoice'].includes(type) && <TagEditor label="Answer choices" values={options} onChange={setOptions} placeholder="Add a choice"/>}
      <Button label={required ? 'Required · tap to make optional' : 'Optional · tap to make required'} secondary={!required} onPress={() => setRequired(value => !value)} />
      <Button label={editingField?'Update question':'Add question'} onPress={addField} />
      {fields.map((field, index) => <View key={field.id} style={styles.record}><Text style={styles.label}>{index + 1}. {field.label} · {field.type} · {field.required ? 'required' : 'optional'}</Text><View style={styles.row}>
        <Button label="Edit" secondary onPress={()=>{setEditingField(field.id);setLabel(field.label);setType(field.type);setRequired(field.required);setOptions(field.options||[]);}}/>
        <Button label="↑" secondary disabled={index===0} onPress={()=>setFields(items=>{const next=[...items];[next[index-1],next[index]]=[next[index],next[index-1]];return next;})}/>
        <Button label="↓" secondary disabled={index===fields.length-1} onPress={()=>setFields(items=>{const next=[...items];[next[index+1],next[index]]=[next[index],next[index+1]];return next;})}/>
        <Button label="Remove" secondary onPress={()=>setFields(items=>items.filter(item=>item.id!==field.id))}/></View></View>)}
      <Notice {...action} />
      <Button label={editingForm?'Save form version':'Save form'} disabled={action.busy || !name.trim() || fields.length === 0} onPress={() => action.run(async () => {
        await request(editingForm?`/forms/${editingForm}`:'/forms',editingForm?'PUT':'POST',{name:name.trim(),description,role,fields});
        setName('');setDescription('');setFields([]);setEditingForm(null);setEditingField(null);await load();
      }, editingForm?'Form updated; submitted responses were preserved.':'Form saved.')} />
      {editingForm&&<Button label="Cancel editing" secondary onPress={()=>{setName('');setDescription('');setFields([]);setEditingForm(null);setEditingField(null);}}/>}
    </Card>
    <Card title="Saved forms">{forms.length ? forms.map(form => <View key={form.id} style={styles.record}><Text style={styles.body}>{form.name} · {form.role} · v{form.version||1} · {form.fields.length} questions {form.archived?'· archived':''}</Text>{!form.archived&&<View style={styles.row}>
      <Button label="Edit" secondary onPress={()=>{setEditingForm(form.id);setName(form.name);setDescription(form.description||'');setRole(form.role);setFields(form.fields);}}/>
      <Button label="Archive" secondary onPress={()=>Alert.alert('Archive this form?','Existing assignments and responses stay available, but this form will not be offered to new members.',[{text:'Cancel',style:'cancel'},{text:'Archive',style:'destructive',onPress:()=>action.run(async()=>{await request(`/forms/${form.id}`,'DELETE');await load();},'Form archived.') }])}/>
    </View>}{form.archived&&<Button label="Restore for new assignments" secondary onPress={()=>action.run(async()=>{await request(`/forms/${form.id}/restore`,'POST');await load();},'Form restored.')}/>}</View>) : <Text style={styles.body}>No forms created yet.</Text>}</Card>
  </>;
}

function MembershipBuilder({ request }) {
  const [name, setName] = useState(''); const [duration, setDuration] = useState('30');
  const [price, setPrice] = useState(''); const [description, setDescription] = useState('');const [benefits,setBenefits]=useState('');const [editing,setEditing]=useState(null);
  const [plans, setPlans] = useState([]); const action = useAction();
  const load = () => request('/memberships').then(setPlans);
  useEffect(() => { action.run(load); }, [request]);
  return <>
    <Card title={editing?'Edit membership plan':'Add a membership plan'}><Field label="Plan name" value={name} onChangeText={setName} placeholder="Monthly" />
      <Field label="Duration (days)" value={duration} onChangeText={setDuration} keyboardType="number-pad" />
      <Field label="Price" value={price} onChangeText={setPrice} keyboardType="decimal-pad" />
      <Field label="What is included" value={description} onChangeText={setDescription} multiline />
      <Field label="Benefits" value={benefits} onChangeText={setBenefits} multiline />
      <Notice {...action} /><Button label="Save membership" disabled={action.busy || !name.trim() || !price.trim()} onPress={() => action.run(async () => {
        const data={name:name.trim(),duration_days:Number(duration),price:Number(price),description,benefits,active:true};
        await request(editing?`/memberships/${editing}`:'/memberships',editing?'PUT':'POST',data);
        setName('');setPrice('');setDescription('');setBenefits('');setEditing(null);await load();
      }, editing?'Membership plan updated. Existing enrollment prices remain unchanged.':'Membership saved.')} />
      {editing&&<Button label="Cancel editing" secondary onPress={()=>{setEditing(null);setName('');setPrice('');setDescription('');setBenefits('');}}/>}
    </Card>
    <Card title="Membership plans">{plans.length ? plans.map(plan => <View key={plan.id} style={styles.record}><Text style={styles.label}>{plan.name} · {plan.duration_days} days · {plan.price} · {plan.active?'Active':'Inactive'}</Text>{!!plan.description && <Text style={styles.body}>{plan.description}</Text>}{!!plan.benefits&&<Text style={styles.body}>{plan.benefits}</Text>}<View style={styles.row}>
      <Button label="Edit" secondary onPress={()=>{setEditing(plan.id);setName(plan.name);setDuration(String(plan.duration_days));setPrice(String(plan.price));setDescription(plan.description||'');setBenefits(plan.benefits||'');}}/>
      <Button label={plan.active?'Deactivate':'Reactivate'} secondary onPress={()=>action.run(async()=>{const data={name:plan.name,duration_days:plan.duration_days,price:plan.price,description:plan.description,benefits:plan.benefits||'',active:!plan.active};if(plan.active)await request(`/memberships/${plan.id}`,'DELETE');else await request(`/memberships/${plan.id}`,'PUT',data);await load();},plan.active?'Plan deactivated.':'Plan reactivated.')}/>
    </View></View>) : <Text style={styles.body}>No membership plans yet.</Text>}</Card>
  </>;
}

function FirstLoginForm({ request, session, onComplete }) {
  const [forms, setForms] = useState([]); const [index, setIndex] = useState(0);
  const [loading, setLoading] = useState(true); const action = useAction();
  useEffect(() => { request('/me/forms').then(result => { const items=result.forms||[];setForms(items);const pending=items.findIndex(item=>!item.submitted);setIndex(Math.max(0,pending)); }).catch(error => action.run(() => Promise.reject(error))).finally(() => setLoading(false)); }, [request]);
  const form = forms[index]; const answers = form?.answers || {};
  useEffect(() => { if (!loading && forms.length === 0) onComplete({ ...session, user: { ...session.user, form_complete: true } }); }, [loading, forms.length]);
  function setAnswer(id, value) { setForms(current => current.map((item, at) => at === index ? { ...item, answers: { ...item.answers, [id]: value } } : item)); }
  function fieldInput(item) {
    if (item.type === 'choice' || item.type === 'multichoice') return <View style={styles.row}>{item.options.map(option => {
      const active = item.type === 'choice' ? answers[item.id] === option : (answers[item.id] || []).includes(option);
      return <Button key={option} label={option} secondary={!active} onPress={() => setAnswer(item.id, item.type === 'choice' ? option : active ? answers[item.id].filter(value => value !== option) : [...(answers[item.id] || []), option])} />;
    })}</View>;
    return <Field label={item.label + (item.required ? ' *' : '')} value={answers[item.id] == null ? '' : String(answers[item.id])} onChangeText={value => setAnswer(item.id, item.type === 'number' && value ? Number(value) : value)} multiline={item.type === 'textarea'} keyboardType={item.type === 'number' ? 'decimal-pad' : 'default'} placeholder={item.placeholder} />;
  }
  if (loading) return <Card title="Loading your profile forms"><ActivityIndicator color={palette.accent} /></Card>;
  if (!form) return null;
  return <Card title={form.name || 'Complete your profile'}>
    <Text style={styles.body}>Form {index + 1} of {forms.length}. Fill in the details your gym requested.</Text>
    {form?.fields.map(item => <View key={item.id} style={styles.field}>{(item.type === 'choice' || item.type === 'multichoice') && <Text style={styles.label}>{item.label}{item.required ? ' *' : ''}</Text>}{fieldInput(item)}</View>)}
    <Notice {...action} />
    <View style={styles.row}>
      {index > 0 && <Button label="Previous" secondary disabled={action.busy} onPress={() => action.run(async () => {
        await request('/me/forms/' + form.id, 'PUT', { answers, draft: true }); setIndex(index - 1);
      })} />}
      <Button label={index === forms.length - 1 ? 'Finish onboarding' : 'Next'} disabled={action.busy} onPress={() => action.run(async () => {
        for (const field of form.fields) {
          const value = answers[field.id];
          if (field.required && (value == null || value === '' || (Array.isArray(value) && value.length === 0))) throw new Error(`${field.label} is required.`);
        }
        const result = await request('/me/forms/' + form.id, 'PUT', { answers });
        if (index < forms.length - 1) setIndex(index + 1);
        else onComplete({ ...session, user: { ...session.user, form_complete: result.form_complete, forms_pending: result.forms_pending } });
      }, 'Form saved.')} />
    </View>
  </Card>;
}

function DailyPlan({ request, traineeId, trainer, compact=false, initialDate=localDay() }) {
  const [dayInput, setDayInput] = useState(initialDate);
  const [day, setDay] = useState(null);
  const [plan, setPlan] = useState(null);
  const [workout, setWorkout] = useState('');
  const [diet, setDiet] = useState('');
  const [showDate,setShowDate]=useState(!compact);
  const action = useAction();
  const path = value => '/trainees/' + traineeId + '/plans/' + value;

  async function load(value) {
    setDay(null);
    const result = await request(path(value));
    setPlan(result);
    setWorkout(result?.workout ?? '');
    setDiet(result?.diet ?? '');
    setDay(value);
  }

  useEffect(() => { action.run(() => load(initialDate)); }, [request, traineeId, initialDate]);

  function toggle(key) {
    action.run(async () => {
      const result = await request(path(day) + '/completion', 'PUT', {
        workout_done: plan.workout_done, diet_done: plan.diet_done, [key]: !plan[key],
      });
      setPlan(result);
    }, 'Completion updated.');
  }

  if (compact && day && !plan && !action.busy && !action.error) return null;
  return (
    <Card title={trainer ? 'Workout and diet planner' : 'Daily plan'}>
      {compact&&!showDate&&<Button label="Choose another date" secondary onPress={()=>setShowDate(true)} />}
      {showDate&&<><DateField label="Plan date" value={dayInput} onChangeText={setDayInput} />
      <Button label="Load date" secondary disabled={action.busy}
        onPress={() => action.run(() => load(dayInput.trim()))} /></>}
      <Notice {...action} />
      {day && <Text style={styles.label}>{day === localDay() ? 'Today · ' + day : day}</Text>}
      {day && trainer && (
        <>
          <Field label="Workout" value={workout} onChangeText={setWorkout} multiline
            placeholder="Exercises, sets, reps and rest" />
          <Field label="Diet" value={diet} onChangeText={setDiet} multiline placeholder="Meals and portions" />
          <Button label="Save plan" disabled={action.busy} onPress={() => action.run(async () => {
            setPlan(await request(path(day), 'PUT', { workout, diet }));
          }, 'Plan saved for ' + day + '.')} />
        </>
      )}
      {day && !trainer && !plan && <Text style={styles.body}>No plan scheduled for this date.</Text>}
      {day && !trainer && plan && (
        <>
          <Text style={styles.label}>Workout</Text>
          <Text style={styles.body}>{plan.workout || 'No workout scheduled.'}</Text>
          {!!plan.workout && <Button label={plan.workout_done ? 'Undo workout completion' : 'Mark workout complete'}
            onPress={() => toggle('workout_done')} secondary={plan.workout_done} disabled={action.busy} />}
          <Text style={styles.label}>Diet</Text>
          <Text style={styles.body}>{plan.diet || 'No diet scheduled.'}</Text>
          {!!plan.diet && <Button label={plan.diet_done ? 'Undo diet completion' : 'Mark diet complete'}
            onPress={() => toggle('diet_done')} secondary={plan.diet_done} disabled={action.busy} />}
        </>
      )}
    </Card>
  );
}

function History({ request, traineeId, canLog = false }) {
  const units=React.useContext(UnitsContext);
  const [history, setHistory] = useState({ plans: [], progress: [] });
  const [day, setDay] = useState(localDay);
  const [weight, setWeight] = useState('');
  const [notes, setNotes] = useState('');
  const action = useAction();
  const path = '/trainees/' + traineeId;
  const load = () => request(path + '/history').then(setHistory);

  useEffect(() => { action.run(load); }, [request, traineeId]);

  return (
    <>
      {canLog && (
        <Card title="Log progress">
          <DateField label="Progress date" value={day} onChangeText={setDay} />
          <Field label={'Weight ('+units+')'} value={weight} onChangeText={setWeight} keyboardType="decimal-pad" />
          <Field label="Progress notes" value={notes} onChangeText={setNotes} multiline />
          <Button label="Save progress" disabled={action.busy} onPress={() => action.run(async () => {
            const numericWeight = weight.trim() ? Number(weight.trim().replace(',', '.')) : null;
            if (numericWeight !== null && (!Number.isFinite(numericWeight) || numericWeight <= 0)) {
              throw new Error('Enter a valid weight.');
            }
            await request(path + '/progress/' + day.trim(), 'PUT', { weight_kg: numericWeight==null?null:inputWeight(numericWeight,units), notes });
            setWeight('');
            setNotes('');
            await load();
          }, 'Progress saved.')} />
        </Card>
      )}
      <Card title="Progress history">
        {!!history.progress.some(e=>e.weight_kg!=null)&&<>
          <Text style={styles.label}>Weight trend</Text>
          {[...history.progress].reverse().filter(e=>e.weight_kg!=null).slice(-30).map(e=><View key={e.day} style={styles.chartRow}>
            <Text style={styles.chartDate}>{e.day.slice(5)}</Text>
            <View style={[styles.chartBar,{width:Math.max(4,e.weight_kg/Math.max(...history.progress.map(p=>p.weight_kg||0))*65)+'%'}]}/>
            <Text style={styles.chartValue}>{displayWeight(e.weight_kg,units)} {units}</Text>
          </View>)}</>}
        <Notice {...action} />
        <Button label="Refresh history" secondary disabled={action.busy} onPress={() => action.run(load)} />
        {history.progress.length === 0 && <Text style={styles.body}>No progress entries yet.</Text>}
        {history.progress.map(entry => (
          <View key={entry.day} style={styles.record}>
            <Text style={styles.label}>{entry.day}{entry.weight_kg != null ? ' · ' + displayWeight(entry.weight_kg,units) + ' ' + units : ''}</Text>
            {!!entry.notes && <Text style={styles.body}>{entry.notes}</Text>}
            {canLog && <Button label="Edit entry" secondary onPress={() => {
              setDay(entry.day);
              setWeight(entry.weight_kg == null ? '' : String(displayWeight(entry.weight_kg,units)));
              setNotes(entry.notes);
            }} />}
          </View>
        ))}
      </Card>
      <Card title="Plan completion">
        {history.plans.length === 0 && <Text style={styles.body}>No scheduled plans yet.</Text>}
        {history.plans.map(entry => (
          <View key={entry.day} style={styles.record}>
            <Text style={styles.label}>{entry.day}</Text>
            {!!entry.has_workout && <Text style={styles.body}>Workout · {entry.workout_done ? 'Complete' : 'Pending'}</Text>}
            {!!entry.has_diet && <Text style={styles.body}>Diet · {entry.diet_done ? 'Complete' : 'Pending'}</Text>}
          </View>
        ))}
      </Card>
    </>
  );
}

function WorkoutTracker({request,traineeId,readOnly=false}) {
  const units=React.useContext(UnitsContext);
  const [date,setDate]=useState(localDay());const [needsLoad,setNeedsLoad]=useState(false);const [sessionId,setSessionId]=useState(null);
  const [dirty,setDirty]=useState(false);const [sessionStatus,setSessionStatus]=useState('draft');
  const [autoBusy,setAutoBusy]=useState(false);const [autoError,setAutoError]=useState('');
  const revision=React.useRef(0);const autoLock=React.useRef(false);
  const serverRevision=React.useRef(null), clientId=React.useRef(null);
  const newClientId=()=>Date.now().toString(36)+'-'+Math.random().toString(36).slice(2);
  const [session,setSession]=useState({notes:'',exercises:[]});const [saved,setSaved]=useState([]);const action=useAction();
  useUnsavedChanges(dirty&&!readOnly);
  function editSession(change){revision.current++;setDirty(true);setSession(change);}
  function emptySet(number=1){return {set_number:number,weight_kg:null,repetitions:null,duration_seconds:null,completed:false,notes:''};}
  function blankExercise(name='',type='weighted'){return {name,exercise_type:type,notes:'',sets:[emptySet()]};}
  function fromSaved(value){return {notes:value.notes||'',exercises:value.exercises.map(ex=>({...ex,sets:ex.sets.map(set=>({...set}))}))};}
  async function loadDay(day=date){
    if(!/^\d{4}-\d{2}-\d{2}$/.test(day))throw new Error('Choose a valid date.');
    const params=new URLSearchParams({trainee_id:String(traineeId)});
    const [history,assigned,legacy]=await Promise.all([
      request(`/workout-sessions?${params}`),request(`/trainees/${traineeId}/assigned-plans`),request(`/trainees/${traineeId}/plans/${day}`).catch(()=>null),
    ]);
    setSaved(history);setNeedsLoad(false);setDirty(false);setAutoError('');
    const existing=history.find(item=>item.workout_date===day);
    if(existing){serverRevision.current=existing.revision;clientId.current=null;setSessionId(existing.id);setSessionStatus(existing.status);setSession(fromSaved(existing));return;}
    serverRevision.current=null;clientId.current=newClientId();setSessionId(null);setSessionStatus('draft');
    const planned=[];
    for(const plan of assigned){
      const definition=scheduledDefinition(plan.schedule,day,plan.start_date,plan.duration_days);
      const entries=Array.isArray(definition?.workout)?definition.workout:definition?.workout?[definition.workout]:[];
      for(const entry of entries){const name=typeof entry==='string'?entry:entry.exercise||entry.name||'';if(name)planned.push({name,type:entry.kind||'weighted',count:Number(entry.sets)||3,reps:Number(entry.reps)||10,weight:entry.weight??null,duration:entry.duration??null});}
    }
    if(legacy?.workout?.trim())planned.push(...legacy.workout.split(/\n|,/).map(name=>name.trim()).filter(Boolean).map(name=>({name,type:'weighted',count:3,reps:10,weight:null})));
    const baseline=history.filter(item=>item.workout_date<day).flatMap(item=>item.exercises.map(ex=>({...ex,sets:ex.sets.filter(entry=>entry.completed),workout_date:item.workout_date}))).filter(ex=>ex.sets.length).sort((a,b)=>b.workout_date.localeCompare(a.workout_date));
    const exercises=planned.map(item=>{
      const previous=baseline.find(ex=>ex.name.toLowerCase()===item.name.toLowerCase());
      return {name:item.name,exercise_type:item.type,notes:'',sets:Array.from({length:Math.max(1,Math.min(50,item.count))},(_,index)=>{
        const prior=previous?.sets[index]||previous?.sets.at(-1);return {set_number:index+1,weight_kg:prior?.weight_kg??item.weight??null,repetitions:prior?.repetitions??item.reps??null,duration_seconds:prior?.duration_seconds??(item.duration?Number(item.duration)*60:null),completed:false,notes:''};
      })};
    });
    setSession({notes:'',exercises});
  }
  useEffect(()=>{action.run(()=>loadDay(date));},[request,traineeId]);
  function changeExercise(index,change){editSession(current=>({...current,exercises:current.exercises.map((item,at)=>at===index?{...item,...change}:item)}));}
  function changeSet(exerciseIndex,setIndex,change){editSession(current=>({...current,exercises:current.exercises.map((exercise,at)=>at!==exerciseIndex?exercise:{...exercise,sets:exercise.sets.map((item,index)=>index===setIndex?{...item,...change}:item)})}));}
  function bodyFor(status){
    return {client_id:sessionId?undefined:(clientId.current||(clientId.current=newClientId())),revision:sessionId?serverRevision.current:undefined,workout_date:date,status,notes:session.notes,exercises:session.exercises.filter(ex=>ex.name.trim()).map(ex=>({...ex,name:ex.name.trim(),sets:ex.sets.map((item,index)=>({...item,set_number:index+1,weight_kg:item.weight_kg===''?null:item.weight_kg==null?null:Number(item.weight_kg),repetitions:item.repetitions===''?null:item.repetitions==null?null:Number(item.repetitions),duration_seconds:item.duration_seconds===''?null:item.duration_seconds==null?null:Number(item.duration_seconds)}))}))};
  }
  function save(status){return action.run(async()=>{
    const body=bodyFor(status);
    let savedSession;
    try{savedSession=await request(sessionId?`/workout-sessions/${sessionId}`:'/workout-sessions',sessionId?'PUT':'POST',body);}
    catch(error){
      if(!error.status){await saveLocal(traineeId,date,{body:bodyFor('draft'),sessionId,serverRevision:serverRevision.current});
        throw new Error('Draft saved on this device. Restore it after reconnecting to sync.');}
      throw error;
    }
    await clearLocal(traineeId,date);setSessionId(savedSession.id);setSession(fromSaved(savedSession));await loadDay(date);
  },status==='completed'?'Workout completed and saved.':'Workout draft saved.');}
  useEffect(()=>{
    if(!dirty||readOnly||needsLoad||sessionStatus==='completed'||action.busy||!session.exercises.some(ex=>ex.name.trim()))return;
    const timer=setTimeout(async()=>{
      if(autoLock.current)return;
      autoLock.current=true;setAutoBusy(true);
      const version=revision.current;
      try{
        const result=await request(sessionId?`/workout-sessions/${sessionId}`:'/workout-sessions',sessionId?'PUT':'POST',bodyFor('draft'));
        serverRevision.current=result.revision;setSessionId(result.id);setAutoError('');
        await clearLocal(traineeId,date).catch(()=>{});
        if(revision.current===version)setDirty(false);
      }catch(error){
        if(!error.status){
          try{await saveLocal(traineeId,date,{body:bodyFor('draft'),sessionId,serverRevision:serverRevision.current});
            setAutoError('Draft saved on this device. Reconnect and restore or save to sync.');
          }catch{setAutoError('Unable to save the local draft. Keep this screen open and retry.');}
        }else setAutoError(error.message);
      }
      finally{autoLock.current=false;setAutoBusy(false);}
    },1500);
    return ()=>clearTimeout(timer);
  },[dirty,session,sessionId,needsLoad,sessionStatus,action.busy,readOnly]);
  const volume=session.exercises.reduce((total,ex)=>total+ex.sets.filter(item=>item.completed).reduce((sum,item)=>sum+(Number(item.weight_kg)||0)*(Number(item.repetitions)||0),0),0);
  const heading=readOnly?'Trainee workout performance':'Workout log';
  return <><Text style={styles.heading}>{heading}</Text>
    {!readOnly&&<Card title="Session">
      <Button label="Restore local draft" secondary onPress={()=>action.run(async()=>{
        const draft=await readLocal(traineeId,date);
        if(!draft)throw new Error('No local draft for this date.');
        Alert.alert('Restore local draft?','Your current edits will be replaced.',[
          {text:'Cancel',style:'cancel'},{text:'Restore',onPress:()=>{
            setSessionId(draft.sessionId);serverRevision.current=draft.serverRevision;
            clientId.current=draft.body.client_id||newClientId();
            setSession({notes:draft.body.notes,exercises:draft.body.exercises});setSessionStatus('draft');setNeedsLoad(false);setDirty(true);revision.current++;
          }}
        ]);
      })}/>
      <Button label="Remove local draft" secondary onPress={()=>Alert.alert('Remove local draft?','This removes the device copy for this date.',[
        {text:'Cancel',style:'cancel'},{text:'Remove',style:'destructive',onPress:()=>action.run(()=>clearLocal(traineeId,date),'Local draft removed.')}
      ])}/>
      <View style={styles.row}><DateField label="Workout date" value={date} onChangeText={value=>{setDate(value);setNeedsLoad(true);}}/><Button label="Load day" secondary disabled={action.busy} onPress={()=>{if(dirty)Alert.alert('Load another day?','Unsaved changes will be discarded.',[
        {text:'Cancel',style:'cancel'},{text:'Load day',style:'destructive',onPress:()=>action.run(()=>loadDay(date))}
      ]);else action.run(()=>loadDay(date));}}/></View>
      <Field label="Session notes" value={session.notes} onChangeText={notes=>editSession(current=>({...current,notes}))} />
      {session.exercises.map((exercise,index)=><View key={index} style={styles.exerciseCard}><View style={styles.row}><Field label="Exercise" value={exercise.name} onChangeText={name=>changeExercise(index,{name})}/><Pressable accessibilityRole="button" accessibilityLabel={`Remove ${exercise.name||'exercise'}`} style={styles.iconButton} onPress={()=>editSession(current=>({...current,exercises:current.exercises.filter((_,at)=>at!==index)}))}><Text style={styles.iconText}>×</Text></Pressable></View>
        <View style={styles.row}>{[['weighted','Weights'],['bodyweight','Bodyweight'],['duration','Timed']].map(([kind,label])=><Button key={kind} label={label} secondary={exercise.exercise_type!==kind} onPress={()=>changeExercise(index,{exercise_type:kind,sets:exercise.sets.map(item=>({...item,weight_kg:kind==='bodyweight'?null:item.weight_kg,duration_seconds:kind==='duration'?item.duration_seconds:null}))})}/>)}</View>
        <Text style={styles.label}>Sets · volume {exercise.exercise_type==='duration'?'—':exercise.sets.filter(item=>item.completed).reduce((sum,item)=>sum+(Number(item.weight_kg)||0)*(Number(item.repetitions)||0),0).toFixed(1)+' '+units}</Text>
        {exercise.sets.map((item,setIndex)=><View key={setIndex} style={styles.setRow}><Text style={styles.setNumber}>{setIndex+1}</Text>
          {exercise.exercise_type==='weighted'&&<View style={styles.stepper}><Pressable accessibilityRole="button" accessibilityLabel="Decrease weight" onPress={()=>changeSet(index,setIndex,{weight_kg:Math.max(0,(Number(item.weight_kg)||0)-(units==='lb'?5/2.2046226218:2.5))})} style={styles.stepButton}><Text style={styles.stepText}>−</Text></Pressable><WeightInput value={item.weight_kg} onChange={weight_kg=>changeSet(index,setIndex,{weight_kg})}/><Pressable accessibilityRole="button" accessibilityLabel="Increase weight" onPress={()=>changeSet(index,setIndex,{weight_kg:(Number(item.weight_kg)||0)+(units==='lb'?5/2.2046226218:2.5)})} style={styles.stepButton}><Text style={styles.stepText}>+</Text></Pressable></View>}
          {exercise.exercise_type!=='duration'&&<View style={styles.stepper}><Pressable accessibilityRole="button" accessibilityLabel="Decrease repetitions" onPress={()=>changeSet(index,setIndex,{repetitions:Math.max(0,(Number(item.repetitions)||0)-1)})} style={styles.stepButton}><Text style={styles.stepText}>−</Text></Pressable><TextInput accessibilityLabel={`Set ${setIndex+1} repetitions`} value={item.repetitions==null?'':String(item.repetitions)} onChangeText={repetitions=>changeSet(index,setIndex,{repetitions})} keyboardType="number-pad" placeholder="reps" placeholderTextColor={palette.muted} style={styles.stepInput}/><Pressable accessibilityRole="button" accessibilityLabel="Increase repetitions" onPress={()=>changeSet(index,setIndex,{repetitions:(Number(item.repetitions)||0)+1})} style={styles.stepButton}><Text style={styles.stepText}>+</Text></Pressable></View>}
          {exercise.exercise_type==='duration'&&<TextInput accessibilityLabel={`Set ${setIndex+1} duration in seconds`} value={item.duration_seconds==null?'':String(item.duration_seconds)} onChangeText={duration_seconds=>changeSet(index,setIndex,{duration_seconds})} keyboardType="number-pad" placeholder="seconds" placeholderTextColor={palette.muted} style={[styles.input,{flex:1}]}/>}
          <Pressable accessibilityRole="checkbox" accessibilityState={{checked:item.completed}} accessibilityLabel={`Mark set ${setIndex+1} complete`} onPress={()=>changeSet(index,setIndex,{completed:!item.completed})} style={[styles.completeToggle,item.completed&&styles.completeToggleActive]}><Text style={[styles.completeText,item.completed&&styles.completeTextActive]}>{item.completed?'✓':'○'}</Text></Pressable>
          <Pressable accessibilityRole="button" accessibilityLabel={`Remove set ${setIndex+1}`} onPress={()=>changeExercise(index,{sets:exercise.sets.filter((_,at)=>at!==setIndex)})} style={styles.removeSet}><Text style={styles.tagRemove}>×</Text></Pressable>
        </View>)}
        <View style={styles.row}><Button label="Add set" secondary onPress={()=>changeExercise(index,{sets:[...exercise.sets,emptySet(exercise.sets.length+1)]})}/>{exercise.sets.length>0&&<Button label="Duplicate last set" secondary onPress={()=>changeExercise(index,{sets:[...exercise.sets,{...exercise.sets.at(-1),set_number:exercise.sets.length+1,completed:false}]})}/>}</View>
        <Field label="Exercise notes" value={exercise.notes||''} onChangeText={notes=>changeExercise(index,{notes})}/>
      </View>)}
      <View style={styles.row}><Button label="Add exercise" secondary onPress={()=>editSession(current=>({...current,exercises:[...current.exercises,blankExercise()]}))}/><Button label="Add bodyweight" secondary onPress={()=>editSession(current=>({...current,exercises:[...current.exercises,blankExercise('', 'bodyweight')]}))}/><Button label="Add timed" secondary onPress={()=>editSession(current=>({...current,exercises:[...current.exercises,blankExercise('', 'duration')]}))}/></View>
      <Text style={styles.label}>Completed session volume · {displayWeight(volume,units)} {units}</Text>{!!autoError&&<Text accessibilityRole="alert" style={styles.error}>{autoError}</Text>}
      {autoBusy&&<Text style={styles.body}>Saving draft…</Text>}
      <Notice {...action}/><View style={styles.row}><Button label="Save draft" secondary disabled={action.busy||needsLoad||autoBusy} onPress={()=>save('draft')}/><Button label="Finish workout" disabled={action.busy||needsLoad||autoBusy} onPress={()=>save('completed')}/></View>
    </Card>}
    <Card title={readOnly?'Recent workout history':'Saved workout sessions'}><Notice {...action}/>{!saved.length&&!action.busy&&<Text style={styles.body}>No workout sessions recorded yet.</Text>}
      {saved.map(item=><View key={item.id} style={styles.record}><Text style={styles.label}>{item.workout_date} · {item.status}</Text><Text style={styles.body}>{item.exercises.map(ex=>ex.name).join(' · ')||'No exercises'} · {item.exercises.reduce((sum,ex)=>sum+ex.sets.filter(set=>set.completed).reduce((s,set)=>s+(Number(set.weight_kg)||0)*(Number(set.repetitions)||0),0),0).toFixed(1)} kg volume</Text>{!!item.notes&&<Text style={styles.body}>{item.notes}</Text>}
        {!readOnly&&<View style={styles.row}><Button label="Edit" secondary onPress={()=>{setDate(item.workout_date);setNeedsLoad(false);serverRevision.current=item.revision;setSessionId(item.id);setSessionStatus(item.status);setDirty(false);setSession(fromSaved(item));}}/><Button label="Delete" secondary onPress={()=>Alert.alert('Delete workout session?','This session will be removed from progress totals.',[{text:'Cancel',style:'cancel'},{text:'Delete',style:'destructive',onPress:()=>action.run(async()=>{await request(`/workout-sessions/${item.id}`,'DELETE');await loadDay(date);},'Workout session deleted.')}])}/></View>}
      </View>)}</Card>
  </>;
}

function WorkoutAnalytics({request,traineeId,readOnly=false}) {
  const units=React.useContext(UnitsContext);
  const [data,setData]=useState({exercises:[],session_count:0});const [exercise,setExercise]=useState('');const [from,setFrom]=useState('');const [to,setTo]=useState('');const action=useAction();
  async function load(){const params=new URLSearchParams({trainee_id:String(traineeId)});if(from.trim())params.set('date_from',from.trim());if(to.trim())params.set('date_to',to.trim());if(exercise)params.set('exercise',exercise);setData(await request(`/workout-progress?${params}`));}
  useEffect(()=>{action.run(load);},[request,traineeId]);
  const selected=data.exercises.find(item=>item.exercise===exercise)||data.exercises[0];
  const maxWeight=Math.max(1,...(selected?.history||[]).map(item=>item.max_weight_kg));const maxVolume=Math.max(1,...(selected?.history||[]).map(item=>item.volume));
  const last30=(selected?.history||[]).filter(item=>item.date>=localDayBefore(30)).length;
  return <><Card title={readOnly?'Workout progress':'Workout Progress'}><Text style={styles.body}>{data.session_count} session{data.session_count===1?'':'s'} in this date range · {last30} exercise sessions in the last 30 days</Text>
    {data.exercises.length>0&&<><Text style={styles.label}>Exercise</Text><View style={styles.row}>{data.exercises.map(item=><Button key={item.exercise} label={item.exercise} secondary={exercise!==item.exercise} onPress={()=>setExercise(exercise===item.exercise?'':item.exercise)}/>)}</View></>}
    <View style={styles.row}><DateField label="From date (optional)" value={from} onChangeText={setFrom}/><DateField label="To date (optional)" value={to} onChangeText={setTo}/></View>
    <Notice {...action}/><Button label="Update progress" secondary disabled={action.busy} onPress={()=>action.run(load)}/>
    {!selected&&!action.busy&&<Text style={styles.body}>No completed sets yet. Log a workout to see exercise progress.</Text>}
    {selected&&<><Text style={styles.cardTitle}>{selected.exercise}</Text><View style={styles.row}><Text style={styles.metric}>PR {displayWeight(selected.max_weight_kg,units)} {units}</Text><Text style={styles.metric}>{selected.total_repetitions} reps</Text><Text style={styles.metric}>{selected.completed_sets} sets</Text><Text style={styles.metric}>{displayWeight(selected.total_volume,units)} {units} volume</Text><Text style={styles.metric}>Change {selected.weight_change_kg>=0?'+':''}{displayWeight(selected.weight_change_kg,units)} {units}</Text><Text style={styles.metric}>{selected.session_count} workouts</Text></View>
      <Text style={styles.label}>Max weight over time</Text>{selected.history.map(item=><View key={'w'+item.date} style={styles.chartRow}><Text style={styles.chartDate}>{item.date.slice(5)}</Text><View style={[styles.chartBar,{width:`${Math.max(4,item.max_weight_kg/maxWeight*72)}%`}]}/><Text style={styles.chartValue}>{displayWeight(item.max_weight_kg,units)} {units}</Text></View>)}
      <Text style={styles.label}>Workout volume over time</Text>{selected.history.map(item=><View key={'v'+item.date} style={styles.chartRow}><Text style={styles.chartDate}>{item.date.slice(5)}</Text><View style={[styles.chartBar,styles.chartBarSecondary,{width:`${Math.max(4,item.volume/maxVolume*72)}%`}]}/><Text style={styles.chartValue}>{item.volume}</Text></View>)}
      <Text style={styles.label}>Repetition progress</Text>{selected.history.map(item=><Text key={'r'+item.date} style={styles.body}>{item.date} · {item.total_repetitions} reps · {item.completed_sets} sets{item.duration_seconds?` · ${item.duration_seconds}s`:''}</Text>)}
      {!!data.weekly_activity?.length&&<><Text style={styles.label}>Weekly workout activity</Text>{data.weekly_activity.map(item=><View key={item.period} style={styles.chartRow}><Text style={styles.chartDate}>{item.period.slice(-3)}</Text><View style={[styles.chartBar,styles.chartBarSecondary,{width:`${Math.max(5,item.sessions/Math.max(...data.weekly_activity.map(row=>row.sessions))*70)}%`}]}/><Text style={styles.chartValue}>{item.sessions}</Text></View>)}</>}
      {!!data.monthly_activity?.length&&<><Text style={styles.label}>Monthly workout activity</Text>{data.monthly_activity.map(item=><View key={item.period} style={styles.chartRow}><Text style={styles.chartDate}>{item.period.slice(5)}</Text><View style={[styles.chartBar,{width:`${Math.max(5,item.sessions/Math.max(...data.monthly_activity.map(row=>row.sessions))*70)}%`}]}/><Text style={styles.chartValue}>{item.sessions}</Text></View>)}</>}</>}
  </Card></>;
}

function localDayBefore(days){const value=new Date();value.setDate(value.getDate()-days);return [value.getFullYear(),String(value.getMonth()+1).padStart(2,'0'),String(value.getDate()).padStart(2,'0')].join('-');}

function Discovery({ request, type }) {
  const [location,setLocation]=useState(null);const [radius,setRadius]=useState('5000');const [custom,setCustom]=useState(false);
  const [minPrice,setMinPrice]=useState('');const [maxPrice,setMaxPrice]=useState('');const [facilities,setFacilities]=useState([]);
  const [items,setItems]=useState([]);const [selected,setSelected]=useState(null);const [selectedPlan,setSelectedPlan]=useState(null);
  const [view,setView]=useState('list');const [sort,setSort]=useState('distance');const [screen,setScreen]=useState('config');const action=useAction();
  async function search(){
    if(!location||!Number.isFinite(location.latitude)||!Number.isFinite(location.longitude))throw new Error('Choose a location before searching.');
    const meters=Number(radius);if(!Number.isFinite(meters)||meters<=0||meters>100000)throw new Error('Enter a radius between 1 and 100,000 meters.');
    const params=new URLSearchParams({latitude:String(location.latitude),longitude:String(location.longitude),radius_m:String(meters)});
    if(type==='membership'){
      if(minPrice.trim())params.set('min_price',minPrice.trim());if(maxPrice.trim())params.set('max_price',maxPrice.trim());
      facilities.filter(item=>item.trim()).forEach(item=>params.append('facilities',item.trim()));
    }
    const result=await request(`${type==='job'?'/jobs/discover':'/gyms/discover'}?${params.toString()}`);
    setItems(result);setSelected(null);setScreen('results');
  }
  const sorted=[...items].sort((a,b)=>sort==='name'?String(a.gym_name||a.name||a.title).localeCompare(String(b.gym_name||b.name||b.title)):sort==='price'?(a.starting_price??Infinity)-(b.starting_price??Infinity):a.distance_m-b.distance_m);
  const title=type==='job'?'Trainer jobs':'Gyms near you';
  if(screen==='config')return <>
    <PhotoBanner photo={type==='job'?'equipment':'gym'} eyebrow="Discover" title={title} subtitle="Choose a location to explore nearby." />
    <Card title="Choose an area"><LocationPicker value={location} onChange={setLocation} request={request} label="Address, area, or city"/>
      <Text style={styles.label}>Search radius</Text><View style={styles.row}>{[[100,'100 m'],[500,'500 m'],[1000,'1 km'],[2000,'2 km'],[5000,'5 km'],[10000,'10 km']].map(([value,label])=><Button key={value} label={label} secondary={Number(radius)!==value||custom} onPress={()=>{setRadius(String(value));setCustom(false);}}/>)}
        <Button label="Custom" secondary={!custom} onPress={()=>setCustom(true)}/></View>
      {custom&&<Field label="Custom radius (meters)" value={radius} onChangeText={setRadius} keyboardType="number-pad"/>}
      {type==='membership'&&<><Text style={styles.label}>Optional filters</Text><View style={styles.row}><Field label="Minimum plan price" value={minPrice} onChangeText={setMinPrice} keyboardType="decimal-pad"/><Field label="Maximum plan price" value={maxPrice} onChangeText={setMaxPrice} keyboardType="decimal-pad"/></View><TagEditor label="Required facilities" values={facilities} onChange={setFacilities} placeholder="Add a facility"/></>}
      <Notice {...action}/><Button label="Search nearby" disabled={action.busy||!location} onPress={()=>action.run(search)}/>
    </Card>
  </>;
  if(screen==='detail'&&selected)return <>
    <View style={styles.screenNav}><Pressable accessibilityRole="button" accessibilityLabel="Back to results" onPress={()=>setScreen('results')} style={styles.iconButton}><Text style={styles.iconText}>‹</Text></Pressable><Text style={styles.topTitle}>Details</Text><View style={styles.navSpacer}/></View>
    <Card title={selected.title||selected.gym_name||selected.name}>
      {selected.images?.[0]&&<Image source={{uri:selected.images[0]}} style={styles.gymImage} accessibilityLabel="Gym photo"/>}
      <Text style={styles.label}>{selected.address||selected.city||selected.gym_name} · {selected.distance_m>=1000?(selected.distance_m/1000).toFixed(1)+' km':selected.distance_m+' m'}</Text>
      {type==='membership'?<>
        {!!selected.contact&&<Text style={styles.body}>Contact · {selected.contact}</Text>}
        {!!selected.facilities?.length&&<Text style={styles.body}>Facilities · {selected.facilities.join(', ')}</Text>}
        {selected.membership_plans?.map(plan=><View key={plan.id} style={styles.record}><Text style={styles.label}>{plan.name} · {plan.price} · {plan.duration_days} days</Text><Text style={styles.body}>{plan.description}{plan.benefits?' · '+plan.benefits:''}</Text>
          <Button label={selectedPlan===plan.id?'Selected · request this plan':'Select plan'} secondary={selectedPlan!==plan.id} onPress={()=>setSelectedPlan(plan.id)}/></View>)}
        <Button label="Request membership" disabled={action.busy} onPress={()=>action.run(async()=>{await request(`/gyms/${selected.id}/requests`,'POST',{membership_id:selectedPlan});setScreen('results');setSelected(null);setSelectedPlan(null);},'Membership request sent.')}/>
      </>:<><Text style={styles.body}>{Object.entries(selected.details||{}).map(([key,value])=>`${key.replace(/_/g,' ')}: ${Array.isArray(value)?value.join(', '):String(value)}`).join('\n')}</Text>
        <Button label="Apply for position" disabled={action.busy} onPress={()=>action.run(()=>request(`/ads/${selected.id}/apply`,'POST'),'Application submitted.')}/></>}
      <Notice {...action}/>
    </Card>
  </>;
  return <>
    <View style={styles.screenNav}><Pressable accessibilityRole="button" accessibilityLabel="Back to search settings" onPress={()=>{setScreen('config');setSelected(null);}} style={styles.iconButton}><Text style={styles.iconText}>‹</Text></Pressable><Text accessibilityRole="header" numberOfLines={1} style={styles.topTitle}>{title}</Text><View style={styles.navSpacer}/></View>
    <View style={styles.resultSummary}><Text numberOfLines={1} style={styles.label}>{location?.address||location?.city||'Selected location'} · {Number(radius)>=1000?`${Number(radius)/1000} km`:`${radius} m`}</Text><Text style={styles.body}>{items.length} result{items.length===1?'':'s'}</Text></View>
    <Notice {...action}/>
    <View style={styles.row}><Button label={view==='list'?'List':'Map'} secondary={view!=='list'} onPress={()=>setView('list')}/><Button label={view==='map'?'Map':'List'} secondary={view!=='map'} onPress={()=>setView('map')}/><Button label={sort==='distance'?'Nearest':'Sort by distance'} secondary={sort!=='distance'} onPress={()=>setSort('distance')}/>{type==='membership'&&<Button label={sort==='price'?'Lowest price':'Sort by price'} secondary={sort!=='price'} onPress={()=>setSort('price')}/>}</View>
    {view==='map'&&location&&<MapView style={styles.map} initialRegion={{latitude:location.latitude,longitude:location.longitude,latitudeDelta:0.1,longitudeDelta:0.1}} region={{latitude:location.latitude,longitude:location.longitude,latitudeDelta:0.1,longitudeDelta:0.1}}>
      {sorted.filter(item=>item.location_lat!=null).map(item=><Marker key={item.id} coordinate={{latitude:item.location_lat,longitude:item.location_lon}} onPress={()=>{setSelected(item);setSelectedPlan(null);setScreen('detail');}}><Callout><Text>{item.gym_name||item.name||item.title}</Text></Callout></Marker>)}
    </MapView>}
    {view==='list'&&<>{!sorted.length&&<Text style={styles.body}>No {type==='job'?'open jobs':'gyms'} found in this radius. Return to search settings to widen the radius or change filters.</Text>}
      {sorted.map(item=><Pressable key={item.id} accessibilityRole="button" accessibilityLabel={`View details for ${item.gym_name||item.name||item.title}`} onPress={()=>{setSelected(item);setSelectedPlan(null);setScreen('detail');}} style={styles.compactCard}>
        {type==='membership'&&item.images?.[0]&&<Image source={{uri:item.images[0]}} style={styles.listImage} accessibilityLabel="Gym photo"/>}
        <View style={styles.resultCopy}><Text numberOfLines={1} style={styles.label}>{item.gym_name||item.name||item.title}</Text><Text numberOfLines={2} style={styles.body}>{item.address||item.city||''}</Text><Text style={styles.body}>{item.distance_m>=1000?(item.distance_m/1000).toFixed(1)+' km':item.distance_m+' m'}{type==='membership'&&item.starting_price!=null?' · from '+item.starting_price:''}</Text></View><Text style={styles.label}>›</Text>
      </Pressable>)}</>}
  </>;
}

function Applications({ request, role }) {
  const [items, setItems] = useState([]); const action = useAction();
  const load = () => request(role==='trainee'?'/membership-requests':'/applications').then(setItems);
  useEffect(() => { action.run(load); }, [request]);
  return <><Text style={styles.heading}>{role==='trainee'?'Membership Requests':'My Applications'}</Text><Notice {...action} />
    {!items.length && !action.busy && <Text style={styles.body}>You have not submitted any requests yet.</Text>}
    {items.map(item => <Card key={item.id} title={item.title||item.plan_name||'Gym membership'}><Text style={styles.body}>{item.gym_name} · {item.status}</Text></Card>)}
  </>;
}

function TemplateManager({ request }) {
  const [items, setItems] = useState([]); const [name, setName] = useState(''); const [category, setCategory] = useState('General Fitness');
  const [duration,setDuration]=useState('7'); const [difficulty,setDifficulty]=useState('Beginner'); const [description,setDescription]=useState('');
  const [tags,setTags]=useState([]); const [instructions,setInstructions]=useState(''); const [schedule,setSchedule]=useState(()=>normalizeSchedule({})); const [search,setSearch]=useState(''); const [editing,setEditing]=useState(null);const [categories,setCategories]=useState([]);const [categoryName,setCategoryName]=useState('');const [renameFrom,setRenameFrom]=useState(null);const [filterCategory,setFilterCategory]=useState('');const [filterDifficulty,setFilterDifficulty]=useState('');const [filterTag,setFilterTag]=useState('');const [preview,setPreview]=useState(null);const [openActions,setOpenActions]=useState(null); const action = useAction();
  useUnsavedChanges(!!name.trim());
  const load = () => Promise.all([request('/templates'),request('/template-categories')]).then(([saved,cats])=>{setItems(saved);setCategories(cats);});
  useEffect(() => { action.run(load); }, [request]);
  return <><Text style={styles.heading}>Training Plan Templates</Text>
    <Card title={editing?'Edit template':'Create a template'}><Field label="Plan name" value={name} onChangeText={setName} /><Field label="Category" value={category} onChangeText={setCategory} />
      <View style={styles.row}>{categories.map(item=><Button key={item} label={item} secondary={category!==item} onPress={()=>setCategory(item)}/>)}</View>
      <Field label="Description" value={description} onChangeText={setDescription} multiline /><Text style={styles.label}>Difficulty</Text><View style={styles.row}>{['Beginner','Intermediate','Advanced'].map(level=><Button key={level} label={level} secondary={difficulty!==level} onPress={()=>setDifficulty(level)}/>)}</View>
      <TagEditor label="Tags" values={tags} onChange={setTags} placeholder="Add a tag"/><Field label="Duration in days" value={duration} onChangeText={setDuration} keyboardType="number-pad" />
      <ScheduleEditor value={schedule} onChange={setSchedule}/>
      <Field label="Additional instructions" value={instructions} onChangeText={setInstructions} multiline />
      <Button label={editing ? 'Save template changes' : 'Create template'} disabled={action.busy || !name.trim()} onPress={() => action.run(async () => {
        const data={name,category,description,difficulty,tags,duration_days:Number(duration),schedule:serializeSchedule(schedule),instructions};
        await request(editing ? `/templates/${editing}` : '/templates',editing ? 'PUT' : 'POST',data); setName('');setEditing(null); await load();
      },editing?'Template updated.':'Template created.')} /></Card>
    <Card title="Manage categories"><Field label={renameFrom?'Rename category':'New category'} value={categoryName} onChangeText={setCategoryName}/><Button label={renameFrom?'Save category name':'Add category'} disabled={action.busy||!categoryName.trim()} onPress={()=>action.run(async()=>{if(renameFrom)await request(`/template-categories/${encodeURIComponent(renameFrom)}`,'PUT',{name:categoryName.trim()});else await request('/template-categories','POST',{name:categoryName.trim()});setCategory(name=>renameFrom===name?categoryName.trim():name);setRenameFrom(null);setCategoryName('');await load();},renameFrom?'Category renamed.':'Category added.')}/>
      {categories.map(item=><View key={item} style={styles.row}><Text style={styles.label}>{item}</Text><Button label="Edit" secondary onPress={()=>{setRenameFrom(item);setCategoryName(item);}}/><Button label="Delete" secondary onPress={()=>Alert.alert('Delete category?','Templates using this category must be moved or archived first.',[{text:'Cancel',style:'cancel'},{text:'Delete',style:'destructive',onPress:()=>action.run(async()=>{await request(`/template-categories/${encodeURIComponent(item)}`,'DELETE');await load();},'Category deleted.')}])}/></View>)}</Card>
    <Field label="Search templates by name, category, or tag" value={search} onChangeText={setSearch} />
    <View style={styles.row}><Button label={filterCategory||'All categories'} secondary onPress={()=>setFilterCategory(v=>v?'':'General Fitness')}/>{categories.map(item=><Button key={item} label={item} secondary={filterCategory!==item} onPress={()=>setFilterCategory(filterCategory===item?'':item)}/>)}</View>
    <View style={styles.row}>{['Beginner','Intermediate','Advanced'].map(level=><Button key={level} label={level} secondary={filterDifficulty!==level} onPress={()=>setFilterDifficulty(filterDifficulty===level?'':level)}/>)}</View>
    <Field label="Filter by tag" value={filterTag} onChangeText={setFilterTag}/>
    <Notice {...action} />
    {items.filter(item=>`${item.name} ${item.category} ${(item.tags||[]).join(' ')}`.toLowerCase().includes(search.toLowerCase())&&(!filterCategory||item.category===filterCategory)&&(!filterDifficulty||item.difficulty===filterDifficulty)&&(!filterTag||item.tags?.some(tag=>tag.toLowerCase().includes(filterTag.toLowerCase())))).map(item => <Card key={item.id} title={item.name}><Text style={styles.body}>{item.category} · {item.difficulty} · {item.duration_days} days</Text>
      <Text style={styles.body}>{item.description}</Text><Text style={styles.body}>Tags · {(item.tags||[]).join(', ')||'None'}</Text>
      <Button label={preview===item.id?'Hide preview':'Preview'} secondary onPress={()=>setPreview(preview===item.id?null:item.id)}/>{preview===item.id&&<><ScheduleSummary schedule={item.schedule}/>{item.instructions&&<Text style={styles.body}>{item.instructions}</Text>}</>}
      <Button label={openActions===item.id?'Close actions':'⋯ Template actions'} secondary onPress={()=>setOpenActions(openActions===item.id?null:item.id)}/>
      {openActions===item.id&&<View style={styles.row}><Button label="Edit" secondary onPress={() => {setEditing(item.id);setName(item.name);setCategory(item.category);setDescription(item.description);setDifficulty(item.difficulty);setTags(item.tags||[]);setDuration(String(item.duration_days));setSchedule(normalizeSchedule(item.schedule));setInstructions(item.instructions||'');}} />
      <Button label="Duplicate" secondary onPress={() => action.run(async () => { await request('/templates','POST',{...item,id:undefined,name:item.name+' copy'}); await load(); },'Template duplicated.')} />
      <Button label="Archive" secondary onPress={() => Alert.alert('Archive template?','The template will be hidden from your library. Existing assigned plans will remain.',[{text:'Cancel',style:'cancel'},{text:'Archive',style:'destructive',onPress:()=>action.run(async () => { await request(`/templates/${item.id}`,'DELETE'); await load(); },'Template archived.')}])} /></View>}</Card>)}
    {!items.length && !action.busy && <Text style={styles.body}>No templates yet.</Text>}
  </>;
}

function ScheduleSummary({schedule}) {
  return <>{Object.entries(normalizeSchedule(schedule)).map(([day,detail])=><View key={day} style={styles.record}><Text style={styles.label}>{day}</Text>{detail.rest_day?<Text style={styles.body}>Rest day</Text>:<>
    {detail.workout.map((item,index)=><Text key={'w'+index} style={styles.body}>Workout · {item.exercise||'Exercise'}{item.kind==='duration'?` · ${item.duration||'—'} min`:` · ${item.sets||'—'} sets × ${item.reps||'—'} reps${item.weight?` · ${item.weight} kg`:item.kind==='bodyweight'?' · bodyweight':''}`}{item.notes?` · ${item.notes}`:''}</Text>)}
    {detail.diet.map((item,index)=><Text key={'d'+index} style={styles.body}>Meal · {item.meal||'Meal'}{item.foods?.length?` · ${item.foods.join(', ')}`:''}{item.quantity?` · ${item.quantity}`:''}{item.notes?` · ${item.notes}`:''}</Text>)}
    {!detail.workout.length&&!detail.diet.length&&<Text style={styles.body}>No exercises or meals planned.</Text>}
  </>}</View>)}</>;
}

function AssignedPlanList({ request, traineeId }) {
  const [plans, setPlans] = useState([]); const action = useAction();
  const load = () => request(`/trainees/${traineeId}/assigned-plans`).then(setPlans);
  useEffect(() => { action.run(load); }, [request, traineeId]);
  return <><Text style={styles.heading}>My Workout and Diet Plans</Text><Notice {...action} />
    {!plans.length && !action.busy && <Text style={styles.body}>No training plan has been assigned yet.</Text>}
    {plans.map(plan => <Card key={plan.id} title={plan.name}><Text style={styles.body}>{plan.start_date||'Legacy schedule'} · {plan.duration_days||'—'} days</Text>{!!plan.instructions&&<Text style={styles.body}>{plan.instructions}</Text>}
      <ScheduleSummary schedule={plan.schedule}/>
    </Card>)}
  </>;
}

function TemplateAssigner({request,traineeId}) {
  const [templates,setTemplates]=useState([]);const [plans,setPlans]=useState([]);const [selected,setSelected]=useState(null);const [editing,setEditing]=useState(null);const [name,setName]=useState('');const [schedule,setSchedule]=useState(()=>normalizeSchedule({}));const [instructions,setInstructions]=useState('');const [start,setStart]=useState(localDay());const [duration,setDuration]=useState('7');const action=useAction();
  useUnsavedChanges(!!name.trim());
  const load=()=>Promise.all([request('/templates'),request(`/trainees/${traineeId}/assigned-plans`)]).then(([saved,assigned])=>{setTemplates(saved);setPlans(assigned);});
  useEffect(()=>{action.run(load);},[request,traineeId]);
  return <><Card title={editing?'Edit assigned plan':'Assign a training plan'}><Text style={styles.body}>Choose a private template or create a new plan. Each assigned copy is independent.</Text>
    {!editing&&templates.map(item=><Button key={item.id} label={item.name+(selected===item.id?' · selected':'')} secondary={selected!==item.id} onPress={()=>{setSelected(item.id);setName(item.name);setSchedule(normalizeSchedule(item.schedule));setInstructions(item.instructions||'');setDuration(String(item.duration_days||7));}} />)}
    <DateField label="Program start date" value={start} onChangeText={setStart}/>
    <Field label="Program duration in days" value={duration} onChangeText={setDuration} keyboardType="number-pad"/>
    <ExerciseLibrary request={request} onSelect={item=>setSchedule(old=>{const next=normalizeSchedule(old);const day=Object.keys(next)[0];return {...next,[day]:{...next[day],rest_day:false,workout:[...next[day].workout,{exercise:item.name,kind:item.type,sets:3,reps:10,weight:'',duration:'',notes:item.instruction}]}};})}/>
    <Field label="Assigned plan name" value={name} onChangeText={setName} /><ScheduleEditor value={schedule} onChange={setSchedule}/>
    <Field label="Additional instructions" value={instructions} onChangeText={setInstructions} multiline/>
    <Button label={editing?'Save assigned plan':'Assign plan copy'} disabled={action.busy||!name.trim()} onPress={()=>action.run(async()=>{const data={name,schedule:serializeSchedule(schedule),instructions,template_id:selected,start_date:start,duration_days:Number(duration)};await request(editing?`/trainees/${traineeId}/assigned-plans/${editing}`:`/trainees/${traineeId}/assigned-plans`,editing?'PUT':'POST',data);setName('');setSchedule(normalizeSchedule({}));setInstructions('');setSelected(null);setEditing(null);await load();},editing?'Assigned plan updated.':'Plan assigned.')} />
    {editing&&<Button label="Cancel editing" secondary onPress={()=>{setEditing(null);setName('');setSchedule(normalizeSchedule({}));setInstructions('');}}/>}<Notice {...action}/>
  </Card>
  <Card title="Assigned plans">{!plans.length&&!action.busy&&<Text style={styles.body}>No plans assigned yet.</Text>}{plans.map(plan=><View key={plan.id} style={styles.record}><Text style={styles.label}>{plan.name}</Text><Text style={styles.body}>{plan.start_date||'Legacy schedule'} · {plan.duration_days||'—'} days</Text><View style={styles.row}><Button label="Edit" secondary onPress={()=>{setEditing(plan.id);setName(plan.name);setSchedule(normalizeSchedule(plan.schedule));setInstructions(plan.instructions||'');setStart(plan.start_date||localDay());setDuration(String(plan.duration_days||7));}}/><Button label="Remove" secondary onPress={()=>Alert.alert('Remove assigned plan?','The assigned copy will be archived. Workout history will stay available.',[{text:'Cancel',style:'cancel'},{text:'Remove',style:'destructive',onPress:()=>action.run(async()=>{await request(`/trainees/${traineeId}/assigned-plans/${plan.id}`,'DELETE');await load();},'Plan removed.')}])}/></View></View>)}</Card></>;
}

function ProfilePanel({ user, request, onSaved, onSignOut, signingOut }) {
  const [name,setName]=useState(user.name);const [details,setDetails]=useState(user.details||'');const action=useAction();
  const [currentPassword,setCurrentPassword]=useState('');const [newPassword,setNewPassword]=useState('');
  return <><Card title="My Profile"><Field label="Full name" value={name} onChangeText={setName} /><Text style={styles.body}>{user.email}</Text>
    <Field label="Profile details" value={details} onChangeText={setDetails} multiline />
    <Text style={styles.body}>{user.gym_id ? 'Associated with a gym' : 'Independent account · no gym joined'}</Text>
    {user.member_code && <Text style={styles.body}>Member code · {user.member_code}</Text>}
    <Notice {...action}/><Button label="Save profile" disabled={action.busy||!name.trim()} onPress={()=>action.run(async()=>{const result=await request('/me/profile','PUT',{name,details});onSaved({...user,...result});},'Profile updated.')} />
    <Button label="Sign out" secondary disabled={signingOut} onPress={onSignOut}/></Card>
    <Card title="Account security"><Field label="Current password" value={currentPassword} onChangeText={setCurrentPassword} secureTextEntry/>
      <Field label="New password (at least 12 characters)" value={newPassword} onChangeText={setNewPassword} secureTextEntry/>
      <Button label="Change password and sign out" disabled={action.busy||!currentPassword||newPassword.length<12} onPress={()=>action.run(async()=>{
        await request('/me/password','POST',{current_password:currentPassword,new_password:newPassword});await onSignOut();
      })}/>
      <Button label="Sign out all devices" secondary disabled={action.busy} onPress={()=>action.run(async()=>{
        await request('/me/logout-all','POST');await onSignOut();
      })}/>
    </Card></>;
}

function InvitationsPanel({request,onAccepted}) {
  const [items,setItems]=useState([]);const action=useAction();
  const load=()=>Promise.all([request('/me/invitations'),request('/me/email-invites')]).then(([old,updated])=>setItems([...old.map(i=>({...i,legacy:true})),...updated]));
  useEffect(()=>{action.run(load);},[request]);
  const respond=(id,accept)=>action.run(async()=>{
    const item=items.find(i=>i.id===id);const result=await request((item.legacy?'/me/invitations/':'/me/email-invites/')+id,'POST',{accept});
    if(accept){onAccepted(result.user);return;}
    await load();
  });
  return <Card title="Gym invitations"><Notice {...action}/>{items.map(item=><View key={(item.legacy?'legacy':'email')+item.id} style={styles.record}>
    <Text style={styles.body}>{item.gym_name} · {item.role}</Text>
    {item.membership&&<Text style={styles.body}>{item.membership.name} · {item.membership.price} · {item.membership.duration_days} days</Text>}
    {item.payload?.plan_quote&&<Text style={styles.body}>{item.payload.plan_quote.name} · {item.payload.plan_quote.price} · {item.payload.plan_quote.duration_days} days</Text>}
    {item.trainer&&<Text style={styles.body}>Trainer · {item.trainer}</Text>}
    <View style={styles.row}>
      <Button label="Accept" disabled={action.busy} onPress={()=>respond(item.id,true)}/>
      <Button label="Decline" secondary disabled={action.busy} onPress={()=>respond(item.id,false)}/>
    </View></View>)}
    {!items.length&&!action.busy&&<Text style={styles.body}>No pending invitations.</Text>}
    <Button label="Refresh invitations" secondary disabled={action.busy} onPress={()=>action.run(load)}/>
  </Card>;
}

function AssociationPanel({request,kind,user,onLeft}) {
  const [data,setData]=useState(null);const action=useAction();
  useEffect(()=>{action.run(()=>request('/me/association').then(setData));},[request]);
  if(kind==='gym')return <Card title="My Gym"><Notice {...action}/>{data?.gym?<><Text style={styles.body}>{data.gym.name}</Text><Text style={styles.body}>Your account is associated with this gym.</Text><Button label="Leave gym" secondary disabled={action.busy} onPress={()=>Alert.alert('Leave this gym?','Your account and workout history will remain. Your trainer assignment will end. Membership payment records are retained; no refund will be initiated.',[
      {text:'Cancel',style:'cancel'},{text:'Leave gym',style:'destructive',onPress:()=>action.run(async()=>{const result=await request('/me/leave-gym','POST');onLeft();Alert.alert('You left the gym',user.role==='trainer'?`${result.affected_trainees.length} trainee(s) were unassigned. The owner was notified. Your templates and history remain.`:'Your account, workout history, and membership records remain. The owner was notified; no refund was initiated.');},'You left the gym.')},
    ])}/></>:!action.busy&&<Text style={styles.body}>You have not joined a gym yet. Find a gym to submit a membership request.</Text>}</Card>;
  return <Card title="My Trainer"><Notice {...action}/>{data?.trainer?<><Text style={styles.body}>{data.trainer.name}</Text><Text style={styles.body}>{data.trainer.email}</Text></>:!action.busy&&<Text style={styles.body}>No trainer has been assigned yet.</Text>}</Card>;
}

function NotificationsPanel({request}) {
  const [items,setItems]=useState([]);const action=useAction();
  const load=()=>request('/owner/notifications').then(setItems);
  useEffect(()=>{action.run(load);},[request]);
  return <><Notice {...action}/>{!items.length&&!action.busy&&<Text style={styles.body}>No gym notifications.</Text>}{items.map(item=><Card key={item.id} title={item.kind==='member_left'?'Member left the gym':'Gym update'}><Text style={styles.body}>{item.message}</Text>
    {item.details?.affected_trainees?.map(person=><Text key={person.id} style={styles.body}>Needs trainer reassignment · {person.name}</Text>)}<Text style={styles.body}>{item.created_at}</Text>
    {!item.read&&<Button label="Mark as read" secondary onPress={()=>action.run(async()=>{await request(`/owner/notifications/${item.id}/read`,'PUT',{});await load();},'Notification marked as read.')}/>}</Card>)}</>;
}

function GymProfileManager({request}) {
  const [gym,setGym]=useState(null);const [location,setLocation]=useState(null);const [facilities,setFacilities]=useState([]);const [images,setImages]=useState([]);
  const [uploads,setUploads]=useState([]);const action=useAction();
  const load=async()=>{const result=await request('/my-gym');setGym(result);setLocation({latitude:result.latitude,longitude:result.longitude,address:result.address,city:result.city,state:result.state,postal_code:result.postal_code});setFacilities(result.facilities||[]);setImages(result.images||[]);};
  useEffect(()=>{action.run(async()=>{await load();setUploads(await request('/owner/gym-images'));});},[request]);
  async function uploadPhoto(){
    await action.run(async()=>{
      const Picker=await import('expo-image-picker');
      const result=await Picker.launchImageLibraryAsync({mediaTypes:['images'],base64:true,quality:0.7});
      if(result.canceled)return;
      const asset=result.assets[0];
      if(!asset.base64||asset.base64.length>7000000)throw new Error('Choose an image under 5 MB.');
      const saved=await request('/owner/gym-images','POST',{image:asset.base64});
      setImages(old=>[...old,saved.url]);
      setUploads(await request('/owner/gym-images'));
    },'Photo uploaded. Save the gym profile to publish it.');
  }
  if(!gym)return <Card title="Gym profile"><Notice {...action}/></Card>;
  return <Card title="Gym profile"><Field label="Gym name" value={gym.name} onChangeText={name=>setGym({...gym,name})}/>
    <LocationPicker value={location} onChange={setLocation} request={request} showAddressFields/>
    <Field label="Contact information" value={gym.contact||''} onChangeText={contact=>setGym({...gym,contact})}/>
    <TagEditor label="Facilities" values={facilities} onChange={setFacilities} placeholder="Add a facility"/>
    <Button label="Upload gym photo" disabled={action.busy||images.length>=20} onPress={uploadPhoto}/>
    {uploads.map(photo=><View key={photo.key} style={styles.record}>
      <Image source={{uri:photo.url}} style={styles.listImage} accessibilityLabel="Uploaded gym photo"/>
      <Button label="Delete uploaded photo" secondary onPress={()=>Alert.alert('Delete photo?','This removes the photo from storage and the gym profile.',[
        {text:'Cancel',style:'cancel'},{text:'Delete',style:'destructive',onPress:()=>action.run(async()=>{
          await request('/owner/gym-images/'+photo.key,'DELETE');setImages(old=>old.filter(v=>v!==photo.url));
          setUploads(old=>old.filter(v=>v.key!==photo.key));
        },'Photo deleted.')}
      ])}/>
    </View>)}
    <StringListEditor label="Gym image URLs" values={images} onChange={setImages} placeholder="https://example.com/gym.jpg"/>
    <Button label={gym.active?'Gym active · tap to deactivate':'Gym inactive · tap to activate'} secondary={!gym.active} onPress={()=>setGym({...gym,active:!gym.active})}/>
    <Button label={gym.discoverable?'Visible in gym discovery · tap to hide':'Hidden from discovery · tap to show'} secondary={!gym.discoverable} onPress={()=>setGym({...gym,discoverable:!gym.discoverable})}/>
    <Notice {...action}/><Button label="Save gym profile" disabled={action.busy||!location?.address||!location?.city} onPress={()=>action.run(async()=>{
      const saved=await request('/my-gym','PUT',{gym_name:gym.name,latitude:location.latitude,longitude:location.longitude,address:location.address,city:location.city,state:location.state||'',postal_code:location.postal_code||'',contact:gym.contact||'',facilities:facilities.map(v=>v.trim()).filter(Boolean),images:images.map(v=>v.trim()).filter(Boolean),active:gym.active,discoverable:gym.discoverable});setGym(saved);setLocation({latitude:saved.latitude,longitude:saved.longitude,address:saved.address,city:saved.city,state:saved.state,postal_code:saved.postal_code});
    },'Gym profile saved.')}/>
  </Card>;
}

function OwnerAds({ request }) {
  const [items,setItems]=useState([]); const [title,setTitle]=useState('');const [gender,setGender]=useState('any');const [qualifications,setQualifications]=useState('');const [experience,setExperience]=useState('');const [salary,setSalary]=useState('');const [employmentType,setEmploymentType]=useState('Full-time');const [description,setDescription]=useState('');const [contact,setContact]=useState(''); const [status,setStatus]=useState('open'); const [editing,setEditing]=useState(null);const [openActions,setOpenActions]=useState(null); const action=useAction();
  const load=()=>request('/owner/ads').then(setItems); useEffect(()=>{action.run(load);},[request]);
  return <><Card title={editing?'Edit trainer job':'Create trainer job'}>
    <Field label="Job title" value={title} onChangeText={setTitle} />
    <Text style={styles.label}>Gender requirement</Text><View style={styles.row}>{[['male','Male'],['female','Female'],['any','Any']].map(([value,label])=><Button key={value} label={label} secondary={gender!==value} onPress={()=>setGender(value)}/>)}</View>
    <Field label="Required qualifications" value={qualifications} onChangeText={setQualifications} multiline/><Field label="Experience requirements" value={experience} onChangeText={setExperience}/><Field label="Salary or range" value={salary} onChangeText={setSalary}/><Text style={styles.label}>Employment type</Text><View style={styles.row}>{['Full-time','Part-time','Contract','Temporary'].map(value=><Button key={value} label={value} secondary={employmentType!==value} onPress={()=>setEmploymentType(value)}/>)}</View><Field label="Job description" value={description} onChangeText={setDescription} multiline/><Field label="Contact information" value={contact} onChangeText={setContact}/>
    <Text style={styles.body}>Job location uses the address saved in My Gym.</Text>
    <Button label={status==='open'?'Recruitment open · tap to close':'Recruitment closed · tap to reopen'} secondary={status!=='open'} onPress={()=>setStatus(v=>v==='open'?'closed':'open')}/>
    <Button label={editing?'Save job changes':'Publish job'} disabled={action.busy||!title.trim()} onPress={()=>action.run(async()=>{const details={gender,qualifications,experience,salary,employment_type:employmentType,description,contact};await request(editing?`/owner/ads/${editing}`:'/owner/ads',editing?'PUT':'POST',{title,details,published:true,status});setTitle('');setQualifications('');setExperience('');setSalary('');setDescription('');setContact('');setStatus('open');setEditing(null);await load();},editing?'Job updated.':'Job published.')} /></Card>
    <Notice {...action} />{items.filter(ad=>ad.status!=='archived').map(ad=><Card key={ad.id} title={ad.title}><View style={styles.cardHeader}><Text style={[styles.body,{flex:1}]}>Trainer recruitment · {ad.status} · {ad.published?'Published':'Unpublished'}</Text><Pressable accessibilityRole="button" accessibilityLabel={`Actions for ${ad.title}`} onPress={()=>setOpenActions(openActions===ad.id?null:ad.id)} style={styles.overflowButton}><Text style={styles.overflowText}>⋯</Text></Pressable></View>
      {openActions===ad.id&&<View style={styles.row}><Button label="Edit" secondary onPress={()=>{const d=ad.details||{};setEditing(ad.id);setTitle(ad.title);setGender(d.gender||'any');setQualifications(d.qualifications||'');setExperience(d.experience||'');setSalary(d.salary||'');setEmploymentType(d.employment_type||'Full-time');setDescription(d.description||'');setContact(d.contact||'');setStatus(ad.status||'open');setOpenActions(null);}} />
      <Button label={ad.published?'Unpublish':'Publish'} secondary onPress={()=>action.run(async()=>{await request(`/owner/ads/${ad.id}`,'PUT',{title:ad.title,details:ad.details,published:!ad.published,status:ad.status||'open'});await load();setOpenActions(null);},ad.published?'Job unpublished.':'Job published.')} />
      <Button label={ad.status==='closed'?'Reopen':'Close'} secondary onPress={()=>action.run(async()=>{await request(`/owner/ads/${ad.id}`,'PUT',{title:ad.title,details:ad.details,published:ad.published,status:ad.status==='closed'?'open':'closed'});await load();setOpenActions(null);},ad.status==='closed'?'Job reopened.':'Job closed.')} />
      <Button label="Archive" secondary onPress={()=>Alert.alert('Archive job?','This job will be hidden from discovery while its requests remain in your history.',[
        {text:'Cancel',style:'cancel'},{text:'Archive',style:'destructive',onPress:()=>action.run(async()=>{await request(`/owner/ads/${ad.id}`,'DELETE');await load();setOpenActions(null);},'Job archived.')},
      ])} /></View>}</Card>)}</>;
}

function OwnerRequests({ request }) {
  const [items,setItems]=useState([]);const [trainers,setTrainers]=useState([]);const [assigned,setAssigned]=useState({}); const action=useAction(); const load=()=>Promise.all([request('/owner/applications'),request('/owner/membership-requests'),request('/members')]).then(([jobs,memberships,members])=>{setItems([...jobs.map(item=>({...item,kind:'job'})),...memberships.map(item=>({...item,kind:'membership'}))]);setTrainers(members.filter(item=>item.role==='trainer'));}); useEffect(()=>{action.run(load);},[request]);
  return <><Text style={styles.heading}>Applications and Membership Requests</Text><Notice {...action}/>
    {!items.length&&!action.busy&&<Text style={styles.body}>No requests yet.</Text>}{items.map(item=><Card key={item.kind+item.id} title={item.applicant_name}><Text style={styles.body}>{item.title||item.plan_name||'Gym membership'} · {item.kind==='job'?'Job application':'Membership request'} · {item.status}</Text>
      {item.kind==='membership'&&item.status==='pending'&&trainers.length>0&&<><Text style={styles.label}>Assign a trainer (optional)</Text><View style={styles.row}>{trainers.map(person=><Button key={person.id} label={person.name+(assigned[item.id]===person.id?' · selected':'')} secondary={assigned[item.id]!==person.id} onPress={()=>setAssigned(current=>({...current,[item.id]:person.id}))}/>)}</View></>}
      {item.status==='pending'&&<View style={styles.row}><Button label="Accept" onPress={()=>action.run(async()=>{const path=item.kind==='job'?`/owner/applications/${item.id}`:`/owner/membership-requests/${item.id}`;await request(path,'PUT',{status:'accepted',trainer_id:assigned[item.id]||null});await load();},'Request accepted.')} />
        <Button label="Reject" secondary onPress={()=>action.run(async()=>{const path=item.kind==='job'?`/owner/applications/${item.id}`:`/owner/membership-requests/${item.id}`;await request(path,'PUT',{status:'rejected'});await load();},'Request rejected.')} /></View>}</Card>)}</>;
}

const DirtyContext=React.createContext(null);
function useUnsavedChanges(dirty){
  const registry=React.useContext(DirtyContext);const key=React.useRef(Symbol('draft'));
  useEffect(()=>{
    if(!registry)return;
    if(dirty)registry.current.add(key.current);
    else registry.current.delete(key.current);
    const id=key.current;
    return ()=>registry.current.delete(id);
  },[dirty,registry]);
}

const UnitsContext=React.createContext('kg');
function PrivacyPanel({request}) {
  const [data,setData]=useState(null);const action=useAction();
  const load=()=>request('/me/privacy').then(setData);
  useEffect(()=>{action.run(load);},[request]);
  const labels={workouts:'Current gym workout sessions',progress:'Weight and daily progress',forms:'Onboarding form answers',past_workouts:'Workout sessions from previous gyms or before joining',past_progress:'Progress from previous gyms or before joining',activity_summary:'Anonymized workout participation summary for the owner',goals:'Coaching goals',nutrition:'Nutrition journal',assessments:'Coaching assessments'};
  return <Card title="Privacy and sharing">
    <Text style={styles.body}>Choose who can view your information. Sharing is off until you enable it. You can withdraw access here at any time.</Text>
    <Notice {...action}/>
    <Button label="Export my data" secondary onPress={()=>Alert.alert('Export personal data?','The system share sheet will receive your personal data.',[
      {text:'Cancel',style:'cancel'},{text:'Continue',onPress:()=>action.run(async()=>{const result=await request('/me/data-export');await Share.share({message:JSON.stringify(result,null,2)});})}
    ])}/>
    {data&&!data.recipients.length&&<Text style={styles.body}>Join a gym to manage sharing with its staff.</Text>}
    {data?.recipients.map(person=><View key={person.id} style={styles.record}><Text style={styles.label}>{person.name} · {person.role}</Text>
      {data.categories.filter(c=>person.role==='owner'?['forms','activity_summary'].includes(c):person.role==='trainer'?['workouts','progress','forms','past_workouts','past_progress','goals','nutrition','assessments'].includes(c):false)
        .filter(c=>data.can_share_forms_only?c==='forms':true).map(category=>{
        const active=!!data.choices.find(c=>c.trainer_id===person.id&&c.category===category&&c.allowed);
        return <Button key={category} label={labels[category]+' · '+(active?'Shared':'Private')} secondary={!active} disabled={action.busy}
          onPress={()=>Alert.alert(active?'Stop sharing?':'Share this information?',person.name+' · '+labels[category],[
            {text:'Cancel',style:'cancel'},{text:active?'Stop sharing':'Share',onPress:()=>action.run(async()=>{
              await request('/me/privacy','PUT',{recipient_id:person.id,category,allowed:!active});await load();
            },'Sharing preference saved.')}
          ])}/>;
      })}</View>)}
  </Card>;
}

function SharedForms({request,traineeId}) {
  const [forms,setForms]=useState(null);const action=useAction();
  useEffect(()=>{action.run(async()=>{
    try{setForms(await request('/trainees/'+traineeId+'/shared-forms'));}
    catch(error){if(error.status===403)setForms([]);else throw error;}
  });},[request,traineeId]);
  return <Card title="Shared onboarding answers"><Notice {...action}/>
    {forms&&!forms.length&&<Text style={styles.body}>No answers have been shared with you.</Text>}
    {forms?.map((form,i)=><View key={i} style={styles.record}><Text style={styles.label}>{form.name}</Text>
      {Object.entries(form.answers).map(([id,value])=><Text key={id} style={styles.body}>
        {form.fields.find(f=>f.id===id)?.label||id} · {Array.isArray(value)?value.join(', '):String(value??'')}</Text>)}</View>)}
  </Card>;
}

function CoachingMessages({request,traineeId}) {
  const [items,setItems]=useState([]);const [body,setBody]=useState('');const action=useAction();
  const path='/coaching/messages'+(traineeId?'?trainee_id='+traineeId:'');
  const load=()=>request(path).then(setItems);
  useEffect(()=>{action.run(load);},[request,traineeId]);
  return <Card title="Coaching messages"><Notice {...action}/>
    {!items.length&&<Text style={styles.body}>No messages yet. Messages are visible to the current trainer and trainee.</Text>}
    {items.map(item=><View key={item.id} style={styles.record}><Text style={styles.body}>{item.body}</Text></View>)}
    <Field label="Message" value={body} onChangeText={setBody} multiline/>
    <Button label="Send message" disabled={action.busy||!body.trim()} onPress={()=>action.run(async()=>{
      await request('/coaching/messages','POST',{body,trainee_id:traineeId||null});setBody('');await load();
    },'Message sent.')}/><Button label="Refresh messages" secondary onPress={()=>action.run(load)}/>
  </Card>;
}

function ExerciseLibrary({request,onSelect}) {
  const [items,setItems]=useState([]);const [search,setSearch]=useState('');const action=useAction();
  useEffect(()=>{action.run(()=>request('/exercise-library').then(setItems));},[request]);
  return <Card title="Exercise library"><Field label="Search exercises or equipment" value={search} onChangeText={setSearch}/><Notice {...action}/>
    {items.filter(item=>(item.name+' '+item.equipment).toLowerCase().includes(search.toLowerCase())).map(item=>
      <View key={item.name} style={styles.record}><Text style={styles.label}>{item.name} · {item.equipment}</Text>
        <Text style={styles.body}>{item.instruction}</Text>{onSelect&&<Button label="Add to first training day" secondary onPress={()=>onSelect(item)}/>}</View>)}
  </Card>;
}

async function syncReminders(enabled,ask=false) {
  const Notifications=await import('expo-notifications');
  const scheduled=await Notifications.getAllScheduledNotificationsAsync();
  for(const item of scheduled.filter(n=>n.content.data?.gymMateReminder))
    await Notifications.cancelScheduledNotificationAsync(item.identifier);
  if(!enabled)return;
  if(Platform.OS==='android')await Notifications.setNotificationChannelAsync('training',{name:'Training reminders',importance:Notifications.AndroidImportance.DEFAULT});
  const permission=ask?await Notifications.requestPermissionsAsync():await Notifications.getPermissionsAsync();
  if(permission.status!=='granted'){
    if(ask)throw new Error('Notification permission is required for reminders.');
    return;
  }
  await Notifications.scheduleNotificationAsync({content:{title:'Gym Mate',body:'Check your training plan and log your workout.',data:{gymMateReminder:true}},
    trigger:{type:Notifications.SchedulableTriggerInputTypes.DAILY,hour:18,minute:0,channelId:'training'}});
}

async function setPushEnabled(request,enabled){
  const saved=await SecureStore.getItemAsync('gymmate.push');
  if(!enabled){
    if(saved)await request('/me/push-device','DELETE',{token:saved});
    await SecureStore.deleteItemAsync('gymmate.push');return;
  }
  const projectId=process.env.EXPO_PUBLIC_EAS_PROJECT_ID;
  if(!projectId)throw new Error('Configure EXPO_PUBLIC_EAS_PROJECT_ID for push notifications.');
  const Notifications=await import('expo-notifications');
  if(Platform.OS==='android')await Notifications.setNotificationChannelAsync('updates',{name:'Gym updates',importance:Notifications.AndroidImportance.DEFAULT});
  const permission=await Notifications.requestPermissionsAsync();
  if(permission.status!=='granted')throw new Error('Notification permission was denied.');
  const token=(await Notifications.getExpoPushTokenAsync({projectId})).data;
  await request('/me/push-device','PUT',{token});
  await SecureStore.setItemAsync('gymmate.push',token);
}

function SettingsPanel({request,onUnits}) {
  const [units,setUnits]=useState('kg');const [reminders,setReminders]=useState(false);const [password,setPassword]=useState('');
  const [push,setPush]=useState(false);const action=useAction();
  useEffect(()=>{SecureStore.getItemAsync('gymmate.push').then(v=>setPush(!!v)).catch(()=>{});},[]);
  useEffect(()=>{action.run(()=>request('/me/preferences').then(p=>{setUnits(p.units);setReminders(!!p.reminders);}));},[request]);
  async function save(){
    await action.run(async()=>{
      await syncReminders(reminders,true);
      await request('/me/preferences','PUT',{units,reminders});onUnits?.(units);
    },'Settings saved.');
  }
  return <Card title="Settings"><Text style={styles.label}>Weight units</Text><View style={styles.row}>{['kg','lb'].map(u=><Button key={u} label={u} secondary={units!==u} onPress={()=>setUnits(u)}/>)}</View>
    <Button label={'Push updates · '+(push?'On':'Off')} secondary={!push} disabled={action.busy} onPress={()=>action.run(async()=>{
      await setPushEnabled(request,!push);setPush(!push);
    },'Push preference saved.')}/>
    <Button label={'Daily 6 pm reminder · '+(reminders?'On':'Off')} secondary={!reminders} onPress={()=>setReminders(v=>!v)}/>
    <Notice {...action}/><Button label="Save settings" disabled={action.busy} onPress={save}/>
    <Button label="Export my account data" secondary onPress={()=>Alert.alert('Export personal data?','The system share sheet will receive your personal data.',[
      {text:'Cancel',style:'cancel'},{text:'Continue',onPress:()=>action.run(async()=>{const result=await request('/me/data-export');await Share.share({message:JSON.stringify(result,null,2)});})}
    ])}/>
    <Button label="Cancel pending deletion request" secondary onPress={()=>action.run(()=>request('/me/deletion-request','DELETE'),'Deletion request cancelled.')}/>
    <Field label="Confirm password for account deletion request" value={password} onChangeText={setPassword} secureTextEntry/>
    <Button label="Request account deletion" secondary disabled={action.busy||!password} onPress={()=>Alert.alert('Request deletion?','Your request will be reviewed by the service operator.',[
      {text:'Cancel',style:'cancel'},{text:'Submit request',style:'destructive',onPress:()=>action.run(async()=>{await request('/me/deletion-request','POST',{password});setPassword('');},'Deletion request submitted.')}
    ])}/></Card>;
}

function CustomerAlerts({request}) {
  const [items,setItems]=useState([]);const action=useAction();
  const load=()=>request('/me/alerts').then(setItems);
  useEffect(()=>{action.run(load);},[request]);
  return <Card title="Updates"><Notice {...action}/>{!items.length&&<Text style={styles.body}>No updates yet.</Text>}
    {items.map(item=><View key={item.id} style={styles.record}><Text style={styles.body}>{item.message}</Text>
      {!item.read_at&&<Button label="Mark as read" secondary onPress={()=>action.run(async()=>{await request('/me/alerts/'+item.id+'/read','PUT');await load();})}/>}</View>)}
    <Button label="Refresh updates" secondary onPress={()=>action.run(load)}/></Card>;
}

function MembershipSummary({request,userId}) {
  const [items,setItems]=useState([]),[offers,setOffers]=useState([]),[options,setOptions]=useState({plans:[]});
  const [payments,setPayments]=useState([]),[selected,setSelected]=useState(null);
  const action=useAction();
  const storageKey='gymmate.checkout.'+userId;
  const load=async()=>{
    const [m,o,p,h]=await Promise.all([request('/me/membership'),request('/me/membership-offers'),
      request('/me/payment-options'),request('/me/payments')]);
    setItems(m);setOffers(o);setOptions(p);setPayments(h);
    const saved=await SecureStore.getItemAsync(storageKey);
    if(saved){
      try{const record=JSON.parse(saved);const payment=h.find(x=>x.id===record.id);
        if(payment&&['applied','abandoned','review','failed','refunded'].includes(payment.state))await SecureStore.deleteItemAsync(storageKey);
      }catch{}
    }
  };
  useEffect(()=>{
    action.run(load);
    const subscription=AppState.addEventListener('change',state=>{if(state==='active')load().catch(()=>{});});
    const timer=setInterval(()=>{if(AppState.currentState==='active')load().catch(()=>{});},15000);
    return ()=>{subscription.remove();clearInterval(timer);};
  },[request,userId]);
  const pay=plan=>Alert.alert('Confirm membership payment',
    plan.name+' · '+plan.duration_days+' days · ₹'+Number(plan.price).toFixed(2)+
    '\nYour new period starts after any remaining membership period.',[
    {text:'Cancel',style:'cancel'},{text:'Continue to payment',onPress:()=>action.run(async()=>{
      let saved=null;
      const raw=await SecureStore.getItemAsync(storageKey);
      if(raw){try{saved=JSON.parse(raw);}catch{}}
      if(saved&&saved.planId!==plan.id)throw new Error('Resolve your previous checkout first.');
      if(!saved){saved={planId:plan.id,key:Date.now().toString(36)+'_'+Math.random().toString(36).slice(2)+'_'+Math.random().toString(36).slice(2)};
        await SecureStore.setItemAsync(storageKey,JSON.stringify(saved));}
      let result;
      try{result=await request('/me/membership/checkout','POST',{membership_id:plan.id,
        expected_amount_minor:Math.round(Number(plan.price)*100),expected_duration_days:plan.duration_days,request_key:saved.key});}
      catch(error){if(!saved.id&&[409,422].includes(error.status)){await SecureStore.deleteItemAsync(storageKey);await load();}throw error;}
      saved.id=result.id;await SecureStore.setItemAsync(storageKey,JSON.stringify(saved));
      await load();
      if(result.checkout_url)await Linking.openURL(result.checkout_url);
    })}]);
  const abandon=id=>Alert.alert('Close checkout?','We will check for an existing payment first. A late payment may require review.',[
    {text:'Keep open',style:'cancel'},{text:'Close',onPress:()=>action.run(async()=>{
      await request('/me/payments/'+id+'/abandon','POST');await load();
    })}]);
  return <><Card title="My membership"><Notice {...action}/>
    {offers.map(o=><View key={o.id} style={styles.record}><Text style={styles.label}>Offer from {o.gym_name}</Text>
      <Text style={styles.body}>{o.quote.name} · {o.quote.duration_days} days · ₹{o.quote.price}</Text>
      {options.payments_required&&Number(o.quote.price)>0?
        <Button label="Review payment" disabled={action.busy} onPress={()=>{setSelected(o.membership_id);}}/>:
        <Button label="Accept offer" disabled={action.busy} onPress={()=>action.run(async()=>{
          await request('/me/membership-offers/'+o.id,'POST',{accept:true});await load();
        },'Offer accepted.')}/>}
      <Button label="Decline offer" secondary disabled={action.busy} onPress={()=>action.run(async()=>{
        await request('/me/membership-offers/'+o.id,'POST',{accept:false});await load();
      })}/></View>)}
    {!items.length&&<Text style={styles.body}>No membership periods recorded.</Text>}
    {items.map((item,i)=><View key={i} style={styles.record}><Text style={styles.label}>{item.plan_name} · {item.status}</Text>
      <Text style={styles.body}>{item.start_date} to {item.end_date} · ₹{item.price}</Text></View>)}
    {items.some(i=>i.status==='active')&&<Button label="Cancel current membership" secondary disabled={action.busy} onPress={()=>Alert.alert('Cancel membership?','Future scheduled periods will also end. Refunds require gym review.',[
      {text:'Keep membership',style:'cancel'},{text:'Cancel membership',style:'destructive',onPress:()=>action.run(async()=>{await request('/me/membership/cancel','POST');await load();},'Membership cancelled.')}
    ])}/>}
  </Card>
  <Card title="Renew or change plan">
    {!options.online_enabled&&<Text style={styles.body}>Online checkout is unavailable until your gym connects its payment account.</Text>}
    {options.plans.map(plan=><View key={plan.id} style={styles.record}>
      <Text style={styles.label}>{plan.name} · ₹{Number(plan.price).toFixed(2)} · {plan.duration_days} days</Text>
      {!!plan.benefits&&<Text style={styles.body}>{plan.benefits}</Text>}
      {Number(plan.price)>0&&<Button label={selected===plan.id?'Confirm plan and pay':'Review and pay'} disabled={!options.online_enabled||action.busy}
        onPress={()=>{setSelected(plan.id);pay(plan);}}/>}
    </View>)}
  </Card>
  <Card title="Payment history">
    {!payments.length&&<Text style={styles.body}>No online payments yet.</Text>}
    {payments.map(p=><View key={p.id} style={styles.record}>
      <Text style={styles.label}>₹{(p.amount_minor/100).toFixed(2)} · {p.state}</Text>
      <Text style={styles.body}>Payment reference {p.id}</Text>
      {!!p.enrollment_id&&<Button label="Share payment receipt" secondary onPress={()=>action.run(async()=>{
        const r=await request('/me/payments/'+p.id+'/receipt');
        await Share.share({message:'Gym Mate payment receipt\n'+r.gym+' · '+r.plan+'\nINR '+(r.amount_minor/100).toFixed(2)+'\nReference '+r.reference+' · '+r.status});
      })}/>}
      {p.state==='ready'&&<Button label="Close checkout" secondary disabled={action.busy} onPress={()=>abandon(p.id)}/>}
      {p.state==='review'&&<Text style={styles.body}>Contact your gym for payment review.</Text>}
    </View>)}
    <Button label="Refresh payment status" secondary onPress={()=>action.run(load)}/>
  </Card></>;
}

function OwnerPayments({request,onSignedOut}) {
  const [account,setAccount]=useState(null),[payments,setPayments]=useState([]);
  const [mfa,setMfa]=useState(false),[password,setPassword]=useState(''),[secret,setSecret]=useState(''),[code,setCode]=useState('');
  const [reviewId,setReviewId]=useState(null);
  const [linking,setLinking]=useState(false);
  const action=useAction();
  const load=()=>Promise.all([request('/owner/payment-account'),request('/owner/payments'),request('/owner/mfa')]).then(([a,p,m])=>{setAccount(a);setPayments(p);setMfa(m.enabled);});
  useEffect(()=>{action.run(load);},[request]);
  return <Card title="Gym payments"><Notice {...action}/>
    {!mfa&&<><Text style={styles.label}>Owner authenticator</Text>
      <Text style={styles.body}>Set up an authenticator before requesting payment reviews.</Text>
      {!secret?<><Field label="Confirm your password" value={password} onChangeText={setPassword} secureTextEntry/>
        <Button label="Set up authenticator" disabled={!password||action.busy} onPress={()=>action.run(async()=>{
          const r=await request('/owner/mfa/setup','POST',{password});setPassword('');setSecret(r.secret);
        })}/></>:<><Text style={styles.body}>Enter this secret into your authenticator app. Keep it private.</Text>
        <Text selectable style={styles.label}>{secret}</Text>
        <Field label="Authenticator code" value={code} onChangeText={setCode} keyboardType="number-pad"/>
        <Button label="Confirm and sign out" disabled={action.busy} onPress={()=>action.run(async()=>{
          await request('/owner/mfa/confirm','POST',{code});setSecret('');setCode('');onSignedOut();
        })}/></>}
    </>}
    <Text style={styles.body}>Payment account · {account?.enabled?'Connected':'Not connected'}</Text>
    <Text style={styles.body}>Account linking and bank changes are verified by the Gym Mate administrator through Razorpay.</Text>
    {account?.request_pending?<Text style={styles.body}>Account request pending verification.</Text>:
      <Button label={account?.enabled?'Request bank account change':'Request account connection'} secondary disabled={!mfa||action.busy}
        onPress={()=>{setLinking(true);setCode('');setReviewId(null);}}/>}
    {linking&&<><Field label="Fresh authenticator code" value={code} onChangeText={setCode} keyboardType="number-pad"/>
      <Button label="Submit account request" disabled={action.busy||code.length!==6} onPress={()=>action.run(async()=>{
        await request('/owner/payment-account/request','POST',{code});setLinking(false);setCode('');await load();
      },'Account request submitted.')}/></>}
    {payments.map(p=><View key={p.id} style={styles.record}>
      <Text style={styles.label}>{p.trainee_name} · {p.plan_name} · ₹{(p.amount_minor/100).toFixed(2)} · {p.state}</Text>
      <Text style={styles.body}>Reference {p.reference||p.id}</Text>
      {p.transfers?.map((t,i)=><Text key={i} style={styles.body}>Transfer · {t.status} · Settlement {t.settlement_status||'pending'}</Text>)}
      <Button label="Request payment review" secondary disabled={action.busy||!mfa} onPress={()=>{setReviewId(p.id);setLinking(false);setCode('');}}/>
      {reviewId===p.id&&<><Field label="Fresh authenticator code" value={code} onChangeText={setCode} keyboardType="number-pad"/>
        <Button label="Submit review request" disabled={action.busy||code.length!==6} onPress={()=>action.run(async()=>{
          await request('/owner/payments/'+p.id+'/review','POST',{reason:'Owner requested payment review',code});
          setReviewId(null);setCode('');
        },'Review requested.')}/></>}
    </View>)}
    <Button label="Refresh payments" secondary onPress={()=>action.run(load)}/>
  </Card>;
}

function OwnerReports({request}) {
  const [data,setData]=useState(null);const action=useAction();
  useEffect(()=>{action.run(()=>request('/owner/reports').then(setData));},[request]);
  return <Card title="Membership reports"><Notice {...action}/>
    <Text style={styles.body}>Members with repeat enrollments · {data?.members_with_repeat_enrollments??'—'}</Text>
    <Text style={styles.body}>Consenting workout participants · {data?.shared_workout_participants??'Insufficient data to report'}</Text>
    {data?.checkins?.map(row=><Text key={row.day} style={styles.body}>{row.day} · {row.checkins} self check-ins</Text>)}
    {data?.months.map(row=><Text key={row.month} style={styles.body}>{row.month} · {row.members} members · {row.enrollments} enrollments</Text>)}
    <Button label="Share CSV report" secondary disabled={!data} onPress={()=>action.run(()=>Share.share({
      message:['Month,Members,Enrollments',...data.months.map(r=>[r.month,r.members,r.enrollments].join(','))].join('\\n')
    }))}/></Card>;
}

function displayWeight(kg,units){return Math.round((Number(kg)||0)*(units==='lb'?2.2046226218:1)*100)/100;}
function inputWeight(value,units){return value===''?null:Number(value)/(units==='lb'?2.2046226218:1);}
function WeightInput({value,onChange,style}) {
  const units=React.useContext(UnitsContext);
  const [text,setText]=useState('');const [focused,setFocused]=useState(false);
  useEffect(()=>{if(!focused)setText(value==null||value===''?'':String(displayWeight(value,units)));},[value,units,focused]);
  return <TextInput accessibilityLabel={'Weight in '+units} value={text} style={style||styles.stepInput}
    placeholder={units} placeholderTextColor={palette.muted} keyboardType="decimal-pad"
    onFocus={()=>setFocused(true)} onBlur={()=>setFocused(false)} onChangeText={v=>{
      const normalized=v.replace(',','.');if(!/^\d*\.?\d*$/.test(normalized))return;
      setText(v);onChange(inputWeight(normalized,units));
    }}/>;
}

function DateField({label,value,onChangeText,placeholder='YYYY-MM-DD'}) {
  const [open,setOpen]=useState(false);const [month,setMonth]=useState(new Date());
  const year=month.getFullYear(), m=month.getMonth(), first=new Date(year,m,1).getDay(), count=new Date(year,m+1,0).getDate();
  function show(){const d=/^\d{4}-\d{2}-\d{2}$/.test(value||'')?new Date(value+'T12:00:00'):new Date();setMonth(Number.isNaN(d.getTime())?new Date():d);setOpen(true);}
  return <View style={styles.field}><Field label={label} value={value} onChangeText={onChangeText} placeholder={placeholder} autoCapitalize="none"/>
    <Button label="Choose date" secondary onPress={show}/>
    <Modal visible={open} transparent animationType="fade" onRequestClose={()=>setOpen(false)}><View style={styles.sheetShade}>
      <View style={styles.sheet}><View style={styles.sheetContent}>
        <View style={styles.row}><Button label="‹" secondary onPress={()=>setMonth(new Date(year,m-1,1))}/>
          <Text style={styles.label}>{month.toLocaleDateString(undefined,{month:'long',year:'numeric'})}</Text>
          <Button label="›" secondary onPress={()=>setMonth(new Date(year,m+1,1))}/></View>
        <View style={{flexDirection:'row',flexWrap:'wrap'}}>{Array.from({length:first+count},(_,i)=><View key={i} style={{width:'14.28%',padding:2}}>
          {i>=first&&<Pressable accessibilityRole="button" onPress={()=>{onChangeText([year,String(m+1).padStart(2,'0'),String(i-first+1).padStart(2,'0')].join('-'));setOpen(false);}} style={styles.weekDay}><Text style={styles.label}>{i-first+1}</Text></Pressable>}</View>)}</View>
        <Button label="Cancel" secondary onPress={()=>setOpen(false)}/></View></View></View></Modal>
  </View>;
}

async function cacheOfflineIdentity(user){
  if(user.role!=='trainee'||!user.form_complete)return;
  const {id,role,name,gym_id,form_complete}=user;
  await SecureStore.setItemAsync('gymmate.offline-identity',JSON.stringify({
    user:{id,role,name,gym_id,form_complete},verifiedAt:Date.now()
  }));
}

export function GymMate({ variant, apiUrl }) {
  const [session, setSession] = useState(null);
  const dirtyRegistry=React.useRef(new Set());
  const [connectionIssue,setConnectionIssue]=useState(false);
  const [ready,setReady]=useState(false);const [restoreError,setRestoreError]=useState('');
  const [units,setUnits]=useState('kg');
  const [privacyStep,setPrivacyStep]=useState(false);
  const [page, setPage] = useState('home');
  const [menuOpen, setMenuOpen] = useState(false);
  const signOut = useAction();
  const token = session?.token;
  const base = (apiUrl || (Platform.OS === 'android'
    ? 'http://10.0.2.2:8000' : 'http://localhost:8000')).replace(/\/$/, '');

  const request = React.useCallback(async (path, method = 'GET', body, auth = token) => {
    if (!__DEV__ && !base.startsWith('https://')) throw new Error('Production API must use HTTPS.');
    const headers = { Accept: 'application/json' };
    if (auth) headers.Authorization = 'Bearer ' + auth;
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    const attempts=method==='GET'?2:1;
    for(let attempt=0;attempt<attempts;attempt++){
      const controller=new AbortController();
      const timer=setTimeout(()=>controller.abort(),path==='/owner/gym-images'&&method==='POST'?60000:15000);
      try{
        response=await fetch(base+path,{method,headers,body:JSON.stringify(body),signal:controller.signal});
        setConnectionIssue(false);break;
      }catch{
        if(attempt===attempts-1){
          setConnectionIssue(true);
          throw new Error(method==='GET'?'Unable to reach Gym Mate. Check your connection.':'Connection lost. Check the saved result before retrying.');
        }
      }finally{clearTimeout(timer);}
    }
    if (response.status === 204) return null;
    const result = await response.json();
    if (!response.ok) {
      if (response.status === 401 && token) setSession(null);
      const detail = result.detail;
      const error=new Error(Array.isArray(detail)
        ? detail.map(issue => issue.loc.slice(1).join('.') + ' · ' + issue.msg).join('\n')
        : detail || 'Request failed. Try again.');
      error.status=response.status;throw error;
    }
    return result;
  }, [base, token]);

  async function restore(){
    setRestoreError('');
    try{
      const saved=await SecureStore.getItemAsync('gymmate.session');
      if(saved){const user=await request('/me','GET',undefined,saved);setSession({token:saved,user});}
      setReady(true);
    }catch(error){
      if(error.status===401){
        await SecureStore.deleteItemAsync('gymmate.session').catch(()=>{});
        await SecureStore.deleteItemAsync('gymmate.offline-identity').catch(()=>{});setReady(true);
      }else{
        const token=await SecureStore.getItemAsync('gymmate.session').catch(()=>null);
        const cached=await SecureStore.getItemAsync('gymmate.offline-identity').catch(()=>null);
        let identity=null;try{identity=cached?JSON.parse(cached):null;}catch{}
        if(token&&identity?.user?.role==='trainee'&&Date.now()-identity.verifiedAt<12*3600000){
          setSession({token,user:identity.user});setReady(true);
        }else setRestoreError(error.message||'Unable to restore your session.');
      }
    }
  }
  useEffect(()=>{restore();},[]);
  useEffect(()=>{
    if(!ready)return;
    if(token)SecureStore.setItemAsync('gymmate.session',token).catch(()=>{});
    else {
      SecureStore.deleteItemAsync('gymmate.session').catch(()=>{});
      SecureStore.deleteItemAsync('gymmate.offline-identity').catch(()=>{});
    }
  },[ready,token]);
  useEffect(()=>{
    if(!token)return;
    let live=true;
    const refresh=()=>request('/me').then(user=>{if(live){
      cacheOfflineIdentity(user).catch(()=>{});setSession(current=>current?{...current,user}:current);
    }}).catch(()=>{});
    request('/me/preferences').then(p=>{if(live){setUnits(p.units);syncReminders(!!p.reminders).catch(()=>{});}}).catch(()=>{});
    const subscription=AppState.addEventListener('change',state=>{if(state==='active')refresh();});
    const timer=setInterval(()=>{if(AppState.currentState==='active')refresh();},60000);
    return ()=>{live=false;clearInterval(timer);subscription.remove();};
  },[token,request]);
  const scrollRef=React.useRef(null);
  const ownerPages=[['home','Dashboard'],['members-hub','Members'],['requests','Requests'],['gym','My gym'],['trainers','Trainers'],['trainees','Trainees'],['profiles','Add member'],['forms','Forms'],['memberships','Memberships'],['payments','Payments'],['ads','Jobs'],['notifications','Notifications'],['reports','Reports'],['product','Gym tools'],['updates','Updates'],['settings','Settings'],['profile','My profile']];
  const trainerPages=[['home','Home'],['profile','My profile'],...(session?.user.gym_id?[['gym','My gym'],['trainees','My trainees'],['plans','Workout and diet management']]:[]),['templates','Plan templates'],['jobs','Find jobs'],['applications','My applications'],['privacy','Privacy and sharing'],['product','Gym tools'],['updates','Updates'],['settings','Settings']];
  const traineePages=[['home','Today'],['profile','My profile'],...(session?.user.gym_id?[['gym','My gym'],['trainer','My trainer'],['assigned','My workout and diet plans']]:[]),['gyms','Find gyms'],['applications','Membership requests'],['workouts','Workout log'],['workout-progress','Workout progress'],['history','Daily progress'],['membership','Membership history'],['messages','Coaching messages'],['product','Gym tools'],['privacy','Privacy and sharing'],['product','Gym tools'],['updates','Updates'],['settings','Settings']];
  const role=session?.user.role;
  const staffPages=[['home','Gym tools'],['profile','My profile'],['product','Gym tools'],['settings','Settings']];
  const navigation=role==='owner'?ownerPages:role==='trainer'?trainerPages:role==='receptionist'?staffPages:traineePages;
  const primary=role==='owner'?[['home','Dashboard'],['members-hub','Members'],['requests','Requests'],['gym','My gym']]
    :role==='receptionist'?[['home','Gym tools'],['profile','Profile']]:role==='trainer'?[['home','Home'],...(session?.user.gym_id?[['trainees','Trainees']]:[]),['templates','Plans'],['jobs','Jobs']]
    :[['home','Today'],['workouts','Workout'],['workout-progress','Progress'],['gyms','Find gyms']];
  const pageTitle=navigation.find(item=>item[0]===page)?.[1]||'Gym Mate';
  function navigate(key){
    const proceed=()=>{dirtyRegistry.current.clear();setPage(key);setMenuOpen(false);
      scrollRef.current?.scrollTo({y:0,animated:false});};
    if(key!==page&&dirtyRegistry.current.size){
      Alert.alert('Leave unsaved changes?','Your current changes may be lost.',[
        {text:'Stay',style:'cancel'},{text:'Leave',style:'destructive',onPress:proceed}]);
    }else proceed();
  }
  async function doSignOut(){await signOut.run(async()=>{await syncReminders(false).catch(()=>{});await setPushEnabled(request,false).catch(()=>{});try {await request('/logout','POST');} finally {setSession(null);setPage('home');setMenuOpen(false);}});}

  return <DirtyContext.Provider value={dirtyRegistry}><UnitsContext.Provider value={units}><SafeAreaProvider>
    <SafeAreaView style={styles.screen}>
      <StatusBar barStyle="light-content" />
      {session&&session.user.form_complete!==false&&<View style={styles.appHeader}>
        <Pressable accessibilityRole="button" accessibilityLabel="Go to home" onPress={()=>navigate('home')} style={styles.headerBrand}>
          <View style={styles.brandMark}><Text style={styles.brandMarkText}>↗</Text></View>
          <View><Text style={styles.headerBrandText}>Gym Mate</Text><Text style={styles.headerContext}>{page==='home'?(role==='owner'?'Owner':role==='trainer'?'Trainer':role==='receptionist'?'Receptionist':'Trainee'):pageTitle}</Text></View>
        </Pressable>
        <Pressable accessibilityRole="button" accessibilityLabel="Open profile" onPress={()=>navigate('profile')} style={styles.avatar}>
          <Text style={styles.avatarText}>{session.user.name?.slice(0,1)?.toUpperCase()||'◉'}</Text>
        </Pressable>
      </View>}
      {connectionIssue&&<View style={styles.record}><Text accessibilityRole="alert" style={styles.error}>Connection unavailable. Changes may not be saved.</Text>
        <Button label="Retry connection" secondary onPress={()=>request('/health','GET',undefined,null).catch(()=>{})}/></View>}
      <ScrollView ref={scrollRef} style={styles.scroll} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        {(!session||session.user.form_complete===false)&&<View style={styles.brand}>
          <View style={styles.brandMark}><Text style={styles.brandMarkText}>↗</Text></View>
          <Text style={styles.product}>Gym Mate</Text>
          <Text style={styles.subtitle}>{variant==='trainer'?'Trainer workspace':'Trainee app'}</Text>
        </View>}
        {!ready?restoreError?<Card title="Connection required"><Text style={styles.error}>{restoreError}</Text>
          <Button label="Retry" onPress={restore}/><Button label="Sign in instead" secondary onPress={async()=>{
            await SecureStore.deleteItemAsync('gymmate.session').catch(()=>{});setRestoreError('');setReady(true);
          }}/></Card>:<ActivityIndicator color={palette.accent}/>:!session?<Login request={request} variant={variant} onLogin={value=>{setPrivacyStep(false);cacheOfflineIdentity(value.user).catch(()=>{});setSession(value);}} />
          :session.user.form_complete===false?<>
            {privacyStep?<><PrivacyPanel request={request}/><Button label="Continue to onboarding" onPress={()=>setPrivacyStep(false)}/></>:<>
              <Button label="Review privacy and sharing" secondary onPress={()=>setPrivacyStep(true)}/>
              <FirstLoginForm request={request} session={session} onComplete={setSession} /></>}
          </>
          :(page==='product'||role==='receptionist'&&page==='home')?<ProductTools request={request} role={role} ui={{Card,Button,Field,Notice,useAction,styles}} />
          :page==='home'?<WorkspaceHome user={session.user} request={request} onNavigate={navigate} />
          :page==='profile'?<ProfilePanel user={session.user} request={request} onSaved={user=>setSession(current=>({...current,user}))} onSignOut={doSignOut} signingOut={signOut.busy} />
          :role==='owner'?(page==='payments'?<OwnerPayments request={request} onSignedOut={()=>setSession(null)}/>:page==='reports'?<OwnerReports request={request}/>:page==='updates'?<CustomerAlerts request={request}/>:page==='settings'?<SettingsPanel request={request} onUnits={setUnits}/>:page==='members-hub'?<>
              <DashboardIntro eyebrow="Owner workspace" title="Members" subtitle="Manage gym profiles and onboarding." />
              <QuickLink symbol="◎" title="Trainers" subtitle="View and manage trainers" onPress={()=>navigate('trainers')} />
              <QuickLink symbol="◎" title="Trainees" subtitle="View and manage trainees" onPress={()=>navigate('trainees')} />
              <QuickLink symbol="+" title="Add member" subtitle="Create or connect a profile" onPress={()=>navigate('profiles')} />
            </>:<OwnerDashboard request={request} page={page} setPage={navigate} />)
          :page==='jobs'||page==='gyms'?<Discovery request={request} type={page==='jobs'?'job':'membership'} />
          :page==='applications'?<Applications request={request} role={role} />
          :page==='templates'?<TemplateManager request={request} />
          :page==='trainees'||page==='plans'?<MemberList request={request} owner={false} />
          :page==='gym'?<AssociationPanel request={request} kind="gym" user={session.user} onLeft={()=>{setSession(current=>({...current,user:{...current.user,gym_id:null,trainer_id:null,membership_id:null,membership_start:null,membership_end:null,forms_pending:0,form_complete:true}}));navigate('home');}} />
          :page==='trainer'?<AssociationPanel request={request} kind="trainer" />
          :page==='assigned'?<AssignedPlanList request={request} traineeId={session.user.id} />
          :page==='workouts'?<WorkoutTracker request={request} traineeId={session.user.id} />
          :page==='workout-progress'?<WorkoutAnalytics request={request} traineeId={session.user.id} />
          :page==='history'?<History request={request} traineeId={session.user.id} canLog />
          :page==='notifications'?<NotificationsPanel request={request} />
          :page==='updates'?<CustomerAlerts request={request}/>
          :page==='membership'?<MembershipSummary request={request} userId={session.user.id}/>
          :page==='privacy'?<PrivacyPanel request={request}/>
          :page==='messages'?<CoachingMessages request={request}/>
          :page==='settings'?<SettingsPanel request={request} onUnits={setUnits}/>
          :null}
        {session && page==='home' && role!=='owner' && !session.user.gym_id && session.user.form_complete!==false &&
          <InvitationsPanel request={request} onAccepted={user=>{setSession(current=>({...current,user}));navigate('home');}}/>}
        {session&&<Notice {...signOut} />}
      </ScrollView>
      {session&&session.user.form_complete!==false&&<>
        <BottomNavigation items={primary} active={page} onSelect={navigate} onMore={()=>setMenuOpen(true)} />
        <NavigationDrawer visible={menuOpen} onClose={()=>setMenuOpen(false)} items={navigation} active={page} onSelect={navigate} />
      </>}
    </SafeAreaView>
  </SafeAreaProvider></UnitsContext.Provider></DirtyContext.Provider>;
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: palette.background },
  scroll: { flex: 1 },
  content: { width: '100%', maxWidth: 620, alignSelf: 'center', paddingHorizontal: 18, paddingTop: 18, paddingBottom: 28, gap: 14 },
  brand: { marginVertical: 16, gap: 8 },
  appHeader: { width: '100%', maxWidth: 620, alignSelf: 'center', paddingHorizontal: 18, paddingVertical: 10, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', borderBottomWidth: 1, borderBottomColor: palette.line },
  headerBrand: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  brandMark: { width: 38, height: 38, borderRadius: 12, backgroundColor: palette.accent, alignItems: 'center', justifyContent: 'center' },
  brandMarkText: { color: palette.background, fontSize: 24, fontWeight: '900' },
  headerBrandText: { color: palette.text, fontSize: 18, fontWeight: '800', letterSpacing: -0.6 },
  headerContext: { color: palette.muted, fontSize: 11, fontWeight: '600' },
  dashboardIntro: { gap: 4, paddingVertical: 4 },
  eyebrow: { color: palette.muted, fontSize: 11, fontWeight: '700', letterSpacing: 1.2, textTransform: 'uppercase' },
  greeting: { color: palette.text, fontSize: 34, fontWeight: '800', letterSpacing: -1.5 },
  sectionTitle: { color: palette.text, fontSize: 22, fontWeight: '800', letterSpacing: -0.6, marginTop: 5 },
  photoBanner: { minHeight: 190, borderRadius: 22, overflow: 'hidden', backgroundColor: palette.surface, justifyContent: 'center' },
  bannerImage: { ...StyleSheet.absoluteFillObject, width: '100%', height: '100%' },
  bannerShade: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(15,10,23,0.47)' },
  bannerContent: { padding: 18, gap: 5, alignItems: 'flex-start' },
  bannerEyebrow: { color: palette.accent, fontSize: 11, fontWeight: '800', letterSpacing: 1.2, textTransform: 'uppercase' },
  bannerTitle: { color: '#FFFFFF', fontSize: 27, fontWeight: '800', letterSpacing: -1 },
  bannerSubtitle: { color: '#F5EFFC', fontSize: 14, fontWeight: '600' },
  bannerButton: { backgroundColor: palette.accent, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 11, marginTop: 7 },
  quickLink: { flexDirection: 'row', alignItems: 'center', gap: 12, backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line, borderRadius: 16, padding: 12, minHeight: 66 },
  quickIcon: { width: 40, height: 40, borderRadius: 12, backgroundColor: '#392A52', alignItems: 'center', justifyContent: 'center' },
  quickSymbol: { color: palette.accent, fontSize: 21, fontWeight: '700' },
  smallBody: { color: palette.muted, fontSize: 13, lineHeight: 19 },
  chevron: { color: palette.muted, fontSize: 24 },
  summaryRow: { flexDirection: 'row', gap: 10 },
  summaryTile: { flex: 1, backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line, borderRadius: 16, padding: 14, gap: 4 },
  summaryValue: { color: palette.accent, fontSize: 28, fontWeight: '800', letterSpacing: -1 },
  weekStrip: { flexDirection: 'row', backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line, borderRadius: 16, paddingVertical: 8, paddingHorizontal: 4 },
  weekDay: { flex: 1, alignItems: 'center', justifyContent: 'center', minHeight: 48, gap: 4 },
  weekLabel: { color: palette.muted, fontSize: 10, fontWeight: '700' },
  weekNumber: { width: 29, height: 29, borderRadius: 15, alignItems: 'center', justifyContent: 'center' },
  weekNumberActive: { backgroundColor: palette.accent },
  weekNumberText: { color: palette.text, fontSize: 14, fontWeight: '700' },
  weekNumberTextActive: { color: palette.background },
  bottomNav: { flexDirection: 'row', justifyContent: 'space-around', alignItems: 'center', paddingHorizontal: 8, paddingVertical: 6, borderTopWidth: 1, borderTopColor: palette.line, backgroundColor: '#211B30' },
  bottomItem: { flex: 1, minHeight: 48, alignItems: 'center', justifyContent: 'center', gap: 2 },
  bottomIcon: { width: 42, height: 26, borderRadius: 12, alignItems: 'center', justifyContent: 'center' },
  bottomIconActive: { backgroundColor: '#392A52' },
  bottomSymbol: { color: palette.muted, fontSize: 19, fontWeight: '700' },
  bottomLabel: { color: palette.muted, fontSize: 10, fontWeight: '600' },
  bottomActiveText: { color: palette.accent, fontWeight: '800' },
  topbar: { minHeight: 56, flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 10, borderBottomWidth: 1, borderBottomColor: palette.line, paddingBottom: 8 },
  topTitle: { flex: 1, textAlign: 'center', color: palette.text, fontSize: 19, fontWeight: '800' },
  iconButton: { width: 46, height: 46, borderRadius: 23, alignItems: 'center', justifyContent: 'center', backgroundColor: palette.surface },
  iconText: { color: palette.text, fontSize: 23, fontWeight: '700' },
  avatar: { width: 42, height: 42, borderRadius: 21, alignItems: 'center', justifyContent: 'center', backgroundColor: palette.accent },
  avatarText: { color: palette.background, fontWeight: '900', fontSize: 18 },
  drawerRoot: { flex: 1, flexDirection: 'row' },
  drawerShade: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(0,0,0,0.58)' },
  drawer: { height: '100%', backgroundColor: palette.surface, paddingTop: 54, paddingHorizontal: 16, paddingBottom: 20, borderTopRightRadius: 22, borderBottomRightRadius: 22, borderRightWidth: 1, borderColor: palette.line, gap: 8, elevation: 12 },
  drawerTitle: { color: palette.accent, fontSize: 25, fontWeight: '900' },
  drawerSubtitle: { color: palette.muted, fontSize: 13, marginBottom: 8 },
  drawerItems: { gap: 5, paddingBottom: 12 },
  drawerItem: { minHeight: 48, justifyContent: 'center', paddingHorizontal: 14, borderRadius: 12 },
  drawerItemActive: { backgroundColor: palette.accent },
  drawerItemText: { color: palette.text, fontSize: 16, fontWeight: '600' },
  drawerItemTextActive: { color: palette.background, fontWeight: '800' },
  cardHeader: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  screenNav: { minHeight: 52, flexDirection: 'row', alignItems: 'center', gap: 10 },
  navSpacer: { width: 46 },
  resultSummary: { borderRadius: 12, padding: 12, backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line },
  inlineInput: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  tag: { minHeight: 36, flexDirection: 'row', alignItems: 'center', gap: 8, borderRadius: 18, paddingLeft: 12, paddingRight: 8, backgroundColor: palette.background, borderWidth: 1, borderColor: palette.line },
  tagText: { color: palette.text, fontSize: 14 },
  tagRemove: { color: palette.accent, fontWeight: '900', fontSize: 20, paddingHorizontal: 4 },
  scheduleDay: { gap: 10, padding: 12, backgroundColor: palette.background, borderRadius: 14, borderWidth: 1, borderColor: palette.line },
  exerciseCard: { gap: 10, padding: 12, borderRadius: 14, backgroundColor: palette.background, borderWidth: 1, borderColor: palette.line },
  setRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6 },
  setNumber: { color: palette.accent, fontWeight: '900', width: 22, textAlign: 'center' },
  stepper: { minHeight: 42, flexDirection: 'row', alignItems: 'center', backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line, borderRadius: 10 },
  stepButton: { width: 32, height: 40, alignItems: 'center', justifyContent: 'center' },
  stepText: { color: palette.accent, fontSize: 21, fontWeight: '900' },
  stepInput: { minWidth: 45, maxWidth: 70, textAlign: 'center', color: palette.text, fontSize: 15, paddingHorizontal: 4, paddingVertical: 6 },
  completeToggle: { width: 40, height: 40, alignItems: 'center', justifyContent: 'center', borderRadius: 20, borderWidth: 1, borderColor: palette.line },
  completeToggleActive: { backgroundColor: palette.accent, borderColor: palette.accent },
  completeText: { color: palette.text, fontSize: 18, fontWeight: '900' },
  completeTextActive: { color: palette.background },
  removeSet: { width: 30, height: 38, alignItems: 'center', justifyContent: 'center' },
  metric: { color: palette.accent, fontSize: 15, fontWeight: '800', padding: 8, backgroundColor: palette.background, borderRadius: 9 },
  chartRow: { minHeight: 32, flexDirection: 'row', alignItems: 'center', gap: 7 },
  chartDate: { width: 42, color: palette.muted, fontSize: 11 },
  chartBar: { minWidth: 4, maxWidth: '72%', height: 14, borderRadius: 7, backgroundColor: palette.accent },
  chartBarSecondary: { backgroundColor: '#70B6A1' },
  chartValue: { color: palette.text, fontSize: 12, fontWeight: '700' },
  overflowButton: { width: 42, height: 42, borderRadius: 21, alignItems: 'center', justifyContent: 'center', backgroundColor: palette.background, borderWidth: 1, borderColor: palette.line },
  overflowText: { color: palette.text, fontWeight: '900', fontSize: 24, lineHeight: 26 },
  product: { fontSize: 43, fontWeight: '900', color: palette.accent, letterSpacing: -1.8 },
  subtitle: { color: palette.muted, fontSize: 16 },
  heading: { color: palette.text, fontSize: 28, fontWeight: '800' },
  card: { backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line, borderRadius: 18, padding: 16, gap: 12 },
  cardTitle: { color: palette.text, fontSize: 21, fontWeight: '800' },
  row: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8 },
  field: { gap: 5 },
  label: { color: palette.text, fontSize: 14, fontWeight: '700' },
  body: { color: palette.muted, fontSize: 16, lineHeight: 23 },
  input: { borderWidth: 1, borderColor: palette.line, backgroundColor: palette.background, color: palette.text,
    borderRadius: 10, minHeight: 48, paddingHorizontal: 12, paddingVertical: 10, fontSize: 16 },
  passwordRow: { flexDirection: 'row', alignItems: 'center', borderWidth: 1, borderColor: palette.line, backgroundColor: palette.background, borderRadius: 10 },
  passwordInput: { flex: 1, borderWidth: 0, backgroundColor: 'transparent' },
  passwordToggle: { minWidth: 62, minHeight: 46, alignItems: 'center', justifyContent: 'center', gap: 2, paddingHorizontal: 8 },
  passwordToggleText: { color: palette.accent, fontSize: 11, fontWeight: '700' },
  eyeShape: { width: 23, height: 14, borderWidth: 1.5, borderColor: palette.accent, borderRadius: 10, alignItems: 'center', justifyContent: 'center' },
  eyePupil: { width: 5, height: 5, borderRadius: 3, backgroundColor: palette.accent },
  eyeSlash: { position: 'absolute', width: 25, height: 1.5, backgroundColor: palette.accent, transform: [{rotate:'-35deg'}] },
  multiline: { minHeight: 94, textAlignVertical: 'top' },
  map: { width: '100%', height: 250, borderRadius: 14, overflow: 'hidden' },
  compactCard: { minHeight: 82, flexDirection: 'row', alignItems: 'center', gap: 12, backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line, borderRadius: 14, padding: 12 },
  listImage: { width: 74, height: 74, borderRadius: 10, backgroundColor: palette.background },
  gymImage: { width: '100%', height: 180, borderRadius: 12, backgroundColor: palette.background },
  resultCopy: { flex: 1, minWidth: 0, gap: 3 },
  button: { minHeight: 46, paddingHorizontal: 14, paddingVertical: 11, borderRadius: 10,
    backgroundColor: palette.accent, alignItems: 'center', justifyContent: 'center' },
  buttonText: { color: palette.background, fontWeight: '800', fontSize: 15 },
  secondary: { backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line },
  secondaryText: { color: palette.text },
  dim: { opacity: 0.55 },
  error: { color: palette.error, lineHeight: 21 },
  record: { borderTopWidth: 1, borderTopColor: palette.line, paddingTop: 10, gap: 5 },
});
