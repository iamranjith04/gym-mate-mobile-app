import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator, Alert, Animated, Image, Modal, Platform, Pressable, ScrollView, StatusBar, StyleSheet,
  Text, TextInput, View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import MapView, { Callout, Marker } from 'react-native-maps';
import * as Location from 'expo-location';

const palette = {
  background: '#101613', surface: '#1B251F', line: '#36473B',
  text: '#F5F8F3', muted: '#B4C5B8', accent: '#C5F47B', error: '#FFB1A8',
};

function localDay() {
  const now = new Date();
  return [now.getFullYear(), now.getMonth() + 1, now.getDate()]
    .map(part => String(part).padStart(2, '0')).join('-');
}

function Field({ label, value, onChangeText, multiline, ...props }) {
  return (
    <View style={styles.field}>
      <Text style={styles.label}>{label}</Text>
      <TextInput
        {...props}
        accessibilityLabel={label}
        value={value}
        onChangeText={onChangeText}
        multiline={multiline}
        placeholderTextColor={palette.muted}
        style={[styles.input, multiline && styles.multiline]}
      />
    </View>
  );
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
  const [registering, setRegistering] = useState(false);
  const [gymRegister, setGymRegister] = useState(false);
  const [name, setName] = useState('');
  const [gym, setGym] = useState('');
  const [gymLocation,setGymLocation]=useState(null);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit() {
    setBusy(true);
    setError('');
    try {
      const credentials = { email: email.trim(), password };
      const session = await request(registering ? (gymRegister ? '/gyms' : '/register') : '/login', 'POST', registering
        ? gymRegister ? { ...credentials, name, gym_name: gym, ...gymLocation } : { ...credentials, name, role: variant }
        : credentials);
      const allowed = variant === 'trainer' ? ['owner', 'trainer'] : ['trainee'];
      if (!allowed.includes(session.user.role)) {
        await request('/logout', 'POST', undefined, session.token);
        throw new Error(variant === 'trainer'
          ? 'Open Gym Mate Trainee to use this account.'
          : 'Open Gym Mate Trainer to use this account.');
      }
      onLogin(session);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title={registering ? (gymRegister ? 'Register your gym' : 'Create your account') : 'Sign in'}>
      {registering && (
        <>
          {gymRegister && <Field label="Gym name" value={gym} onChangeText={setGym} />}
          <Field label="Your name" value={name} onChangeText={setName} />
          {gymRegister && <LocationPicker value={gymLocation} onChange={setGymLocation} request={request} showAddressFields />}
        </>
      )}
      <Field label="Email" value={email} onChangeText={setEmail}
        autoCapitalize="none" keyboardType="email-address" autoComplete="email" />
      <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry />
      <Notice busy={busy} error={error} />
      <Button label={registering ? (gymRegister ? 'Create gym account' : 'Create account') : 'Sign in'} onPress={submit} disabled={busy || (gymRegister && (!gymLocation?.latitude && gymLocation?.latitude !== 0 || !gymLocation?.longitude && gymLocation?.longitude !== 0 || !gymLocation?.address?.trim() || !gymLocation?.city?.trim()))} />
      <Button label={registering ? 'Back to sign in' : `Create ${variant} account`} secondary disabled={busy}
        onPress={() => { setRegistering(!registering); setGymRegister(false); setError(''); }} />
      {variant === 'trainer' && <Button label="Register a gym" secondary disabled={busy}
        onPress={() => { setRegistering(true); setGymRegister(true); setGymLocation(null); setError(''); }} />}
    </Card>
  );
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
        <History request={request} traineeId={selected.id} />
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
      {members.map(member => (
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
      ))}
    </>
  );
}

function MemberForm({ request, trainers, onAdded }) {
  const [role, setRole] = useState('trainer');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [trainerId, setTrainerId] = useState(null);
  const [forms, setForms] = useState([]);
  const [memberships, setMemberships] = useState([]);
  const [formIds, setFormIds] = useState([]);
  const [membershipId, setMembershipId] = useState(null);
  const action = useAction();

  useEffect(() => {
    Promise.all([request('/forms'), request('/memberships')]).then(([items, plans]) => {
      setForms(items); setMemberships(plans);
    }).catch(() => {});
  }, [request]);

  function save() {
    action.run(async () => {
      const member = await request('/members', 'POST', {
        role, name, email: email.trim(), password,
        trainer_id: role === 'trainee' ? trainerId : null,
        form_ids: formIds,
        membership_id: role === 'trainee' ? membershipId : null,
      });
      onAdded(member);
      setName('');
      setEmail('');
      setPassword('');
      setTrainerId(null);
      setFormIds([]);
      setMembershipId(null);
    }, 'Profile created.');
  }

  return (
    <Card title="Add a profile">
      <View style={styles.row}>
        {['trainer', 'trainee'].map(option => (
          <Button key={option} label={option === 'trainer' ? 'Trainer' : 'Trainee'}
            secondary={role !== option} onPress={() => { setRole(option); setFormIds([]); if (option === 'trainer') setMembershipId(null); }} disabled={action.busy} />
        ))}
      </View>
      <Field label="Full name" value={name} onChangeText={setName} />
      <Field label="Email" value={email} onChangeText={setEmail} keyboardType="email-address" autoCapitalize="none" />
      <Field label="Sign-in password" value={password} onChangeText={setPassword} secureTextEntry />
      <Text style={styles.label}>Onboarding forms · tap in the order they should appear</Text>
      {forms.filter(form => form.role === role).length === 0 && <Text style={styles.body}>No {role} forms yet. This profile can join without onboarding forms.</Text>}
      {forms.filter(form => form.role === role).map(form => (
        <View key={form.id} style={styles.row}><Button label={form.name + (formIds.includes(form.id) ? ` · ${formIds.indexOf(form.id) + 1}` : '')}
          secondary={!formIds.includes(form.id)} onPress={() => setFormIds(current => current.includes(form.id) ? current.filter(id => id !== form.id) : [...current, form.id])} />
          {formIds.includes(form.id) && <Button label="↑" secondary disabled={formIds.indexOf(form.id) === 0} onPress={() => setFormIds(current => { const at=current.indexOf(form.id); if (!at) return current; const next=[...current]; [next[at-1],next[at]]=[next[at],next[at-1]]; return next; })} />}
          {formIds.includes(form.id) && <Button label="↓" secondary disabled={formIds.indexOf(form.id) === formIds.length-1} onPress={() => setFormIds(current => { const at=current.indexOf(form.id); if (at===current.length-1) return current; const next=[...current]; [next[at+1],next[at]]=[next[at],next[at+1]]; return next; })} />}</View>
      ))}
      {role === 'trainee' && <>
        <Text style={styles.label}>Gym membership</Text>
        <Button label="No membership" secondary={!membershipId} onPress={() => setMembershipId(null)} />
        {memberships.filter(plan=>plan.active).map(plan => <Button key={plan.id}
          label={`${plan.name} · ${plan.duration_days} days · ${plan.price}` + (membershipId === plan.id ? ' · selected' : '')}
          secondary={membershipId !== plan.id} onPress={() => setMembershipId(plan.id)} />)}
      </>}
      {role === 'trainee' && (
        <>
          <Text style={styles.label}>{trainers.length ? 'Assign a trainer' : 'Add a trainer first.'}</Text>
          {trainers.map(trainer => (
            <Button key={trainer.id} label={trainer.name + (trainerId === trainer.id ? ' (selected)' : '')}
              secondary={trainerId !== trainer.id} onPress={() => setTrainerId(trainer.id)} disabled={action.busy} />
          ))}
        </>
      )}
      <Notice {...action} />
      <Button label="Create profile" onPress={save} disabled={action.busy} />
    </Card>
  );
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
  const title = { trainers: 'Trainers', trainees: 'Trainees', profiles: 'Create profile', forms: 'Form builder', memberships: 'Gym memberships', ads: 'Trainer job listings', requests: 'Requests', gym: 'Gym profile' }[page];

  return <>
    <Text style={styles.heading}>{title}</Text>
    {page === 'trainers' || page === 'trainees' ? <>
      <Notice {...action} />
      <Button label="Refresh list" secondary disabled={action.busy} onPress={() => action.run(load)} />
      {(page === 'trainers' ? trainers : trainees).map(member => <Card key={member.id} title={member.name}>
        <Text style={styles.label}>{member.member_code || (member.role === 'trainer' ? 'TR' : 'CL') + String(member.id).padStart(6, '0')}</Text>
        <Text style={styles.body}>{member.email}</Text>
        {!!member.details && <Text style={styles.body}>{member.details}</Text>}
        {member.role === 'trainee' && <Text style={styles.label}>Trainer · {trainers.find(t => t.id === member.trainer_id)?.name || 'Unassigned'}</Text>}
        {member.role === 'trainee' && member.membership_id && <Text style={styles.body}>{membershipPlans.find(plan => plan.id === member.membership_id)?.name || 'Membership'}{member.membership_start ? ' · ' + member.membership_start : ''}{member.membership_end ? ' to ' + member.membership_end : ''}</Text>}
        {member.form_id && <Text style={styles.body}>First-login form: {member.form_complete ? 'complete' : 'pending'}</Text>}
        {member.form_complete && member.form_answers && Object.entries(member.form_answers).map(([fieldId, answer]) => {
          const field = member.form_fields?.find(item => item.id === fieldId);
          if (answer == null || answer === '' || (Array.isArray(answer) && answer.length === 0)) return null;
          return <Text key={fieldId} style={styles.body}>{field?.label || fieldId} · {Array.isArray(answer) ? answer.join(', ') : String(answer)}</Text>;
        })}
        <Pressable accessibilityRole="button" accessibilityLabel={`Manage ${member.name}`} onPress={()=>setEditingMember(member)} style={styles.overflowButton}><Text style={styles.overflowText}>⋯</Text></Pressable>
      </Card>)}
      {(page === 'trainers' ? trainers : trainees).length === 0 && !action.busy && <Text style={styles.body}>No {page} yet. Use Add member to create the first profile.</Text>}
    </> : page === 'gym' ? <GymProfileManager request={request} /> : page === 'ads' ? <OwnerAds request={request} /> : page === 'requests' ? <OwnerRequests request={request} /> : page === 'profiles' ? <MemberForm request={request} trainers={trainers} onAdded={member => {
      setMembers(current => [...current, member]); setPage(member.role === 'trainer' ? 'trainers' : 'trainees');
    }} /> : page === 'forms' ? <FormBuilder request={request} /> : <MembershipBuilder request={request} />}
    <MemberEditor request={request} member={editingMember} trainers={trainers} memberships={membershipPlans} onClose={()=>setEditingMember(null)}
      onSaved={updated=>{setMembers(current=>current.map(item=>item.id===updated.id?{...item,...updated}:item));setEditingMember(null);}}
      onRemoved={id=>{setMembers(current=>current.filter(item=>item.id!==id));setEditingMember(null);}} />
  </>;
}

function MemberEditor({request,member,trainers,memberships,onClose,onSaved,onRemoved}) {
  const [name,setName]=useState('');const [details,setDetails]=useState('');const [trainerId,setTrainerId]=useState(null);const [membershipId,setMembershipId]=useState(null);const action=useAction();
  useEffect(()=>{if(member){setName(member.name);setDetails(member.details||'');setTrainerId(member.trainer_id||null);setMembershipId(member.membership_id||null);}},[member?.id]);
  if(!member)return null;
  const save=()=>action.run(async()=>{const updated=await request(`/members/${member.id}`,'PUT',{name,details,trainer_id:member.role==='trainee'?trainerId:null,membership_id:member.role==='trainee'?membershipId:null});onSaved(updated);},'Member updated.');
  return <Modal transparent visible animationType="slide" onRequestClose={onClose}>
    <View style={styles.sheetShade}><Pressable style={StyleSheet.absoluteFill} accessibilityLabel="Close member editor" onPress={onClose}/>
      <View style={styles.sheet}><ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={styles.sheetContent}>
        <Text style={styles.cardTitle}>Manage {member.name}</Text><Text style={styles.body}>{member.role} · {member.email}</Text>
        <Field label="Full name" value={name} onChangeText={setName}/><Field label="Profile details" value={details} onChangeText={setDetails} multiline/>
        {member.role==='trainee'&&<><Text style={styles.label}>Assigned trainer</Text><View style={styles.row}><Button label="Unassigned" secondary={!trainerId} onPress={()=>setTrainerId(null)}/>{trainers.map(person=><Button key={person.id} label={person.name+(trainerId===person.id?' · selected':'')} secondary={trainerId!==person.id} onPress={()=>setTrainerId(person.id)}/>)}</View>
          <Text style={styles.label}>Membership plan</Text><View style={styles.row}><Button label="No plan" secondary={!membershipId} onPress={()=>setMembershipId(null)}/>{memberships.filter(plan=>plan.active).map(plan=><Button key={plan.id} label={`${plan.name} · ${plan.price}`+(membershipId===plan.id?' · selected':'')} secondary={membershipId!==plan.id} onPress={()=>setMembershipId(plan.id)}/>)}</View></>}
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
  const [options, setOptions] = useState('');
  const [forms, setForms] = useState([]);
  const action = useAction();
  const load = () => request('/forms').then(setForms);
  useEffect(() => { action.run(load); }, [request]);
  function addField() {
    if (!label.trim()) return;
    const field={id:editingField||'field_'+Date.now().toString(36),label:label.trim(),type,required,
      options:['choice','multichoice'].includes(type)?options.split(',').map(value=>value.trim()).filter(Boolean):[],placeholder:''};
    setFields(items=>editingField?items.map(item=>item.id===editingField?field:item):[...items,field]);
    setLabel(''); setOptions('');setEditingField(null);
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
      {['choice','multichoice'].includes(type) && <Field label="Choices, separated by commas" value={options} onChangeText={setOptions} placeholder="Beginner, Intermediate, Advanced" />}
      <Button label={required ? 'Required · tap to make optional' : 'Optional · tap to make required'} secondary={!required} onPress={() => setRequired(value => !value)} />
      <Button label={editingField?'Update question':'Add question'} onPress={addField} />
      {fields.map((field, index) => <View key={field.id} style={styles.record}><Text style={styles.label}>{index + 1}. {field.label} · {field.type} · {field.required ? 'required' : 'optional'}</Text><View style={styles.row}>
        <Button label="Edit" secondary onPress={()=>{setEditingField(field.id);setLabel(field.label);setType(field.type);setRequired(field.required);setOptions((field.options||[]).join(', '));}}/>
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
      <Button label="Archive" secondary onPress={()=>Alert.alert('Archive this form?','Unsubmitted assignments will be released. Previous responses remain stored.',[{text:'Cancel',style:'cancel'},{text:'Archive',style:'destructive',onPress:()=>action.run(async()=>{await request(`/forms/${form.id}`,'DELETE');await load();},'Form archived.') }])}/>
    </View>}</View>) : <Text style={styles.body}>No forms created yet.</Text>}</Card>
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

function DailyPlan({ request, traineeId, trainer }) {
  const [dayInput, setDayInput] = useState(localDay);
  const [day, setDay] = useState(null);
  const [plan, setPlan] = useState(null);
  const [workout, setWorkout] = useState('');
  const [diet, setDiet] = useState('');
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

  useEffect(() => { action.run(() => load(localDay())); }, [request, traineeId]);

  function toggle(key) {
    action.run(async () => {
      const result = await request(path(day) + '/completion', 'PUT', {
        workout_done: plan.workout_done, diet_done: plan.diet_done, [key]: !plan[key],
      });
      setPlan(result);
    }, 'Completion updated.');
  }

  return (
    <Card title={trainer ? 'Workout and diet planner' : 'Daily plan'}>
      <Field label="Plan date (YYYY-MM-DD)" value={dayInput} onChangeText={setDayInput}
        autoCapitalize="none" placeholder={localDay()} />
      <Button label="Load date" secondary disabled={action.busy}
        onPress={() => action.run(() => load(dayInput.trim()))} />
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
          <Field label="Date (YYYY-MM-DD)" value={day} onChangeText={setDay} />
          <Field label="Weight (kg)" value={weight} onChangeText={setWeight} keyboardType="decimal-pad" />
          <Field label="Progress notes" value={notes} onChangeText={setNotes} multiline />
          <Button label="Save progress" disabled={action.busy} onPress={() => action.run(async () => {
            const numericWeight = weight.trim() ? Number(weight.trim().replace(',', '.')) : null;
            if (numericWeight !== null && (!Number.isFinite(numericWeight) || numericWeight <= 0)) {
              throw new Error('Enter a valid weight in kilograms.');
            }
            await request(path + '/progress/' + day.trim(), 'PUT', { weight_kg: numericWeight, notes });
            setWeight('');
            setNotes('');
            await load();
          }, 'Progress saved.')} />
        </Card>
      )}
      <Card title="Progress history">
        <Notice {...action} />
        <Button label="Refresh history" secondary disabled={action.busy} onPress={() => action.run(load)} />
        {history.progress.length === 0 && <Text style={styles.body}>No progress entries yet.</Text>}
        {history.progress.map(entry => (
          <View key={entry.day} style={styles.record}>
            <Text style={styles.label}>{entry.day}{entry.weight_kg != null ? ' · ' + entry.weight_kg + ' kg' : ''}</Text>
            {!!entry.notes && <Text style={styles.body}>{entry.notes}</Text>}
            {canLog && <Button label="Edit entry" secondary onPress={() => {
              setDay(entry.day);
              setWeight(entry.weight_kg == null ? '' : String(entry.weight_kg));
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

function Discovery({ request, type }) {
  const [location,setLocation]=useState(null);const [radius,setRadius]=useState('5000');const [custom,setCustom]=useState(false);
  const [minPrice,setMinPrice]=useState('');const [maxPrice,setMaxPrice]=useState('');const [facilities,setFacilities]=useState('');
  const [items,setItems]=useState([]);const [selected,setSelected]=useState(null);const [selectedPlan,setSelectedPlan]=useState(null);
  const [view,setView]=useState('list');const [sort,setSort]=useState('distance');const action=useAction();
  async function load(){
    if(!location||!Number.isFinite(location.latitude)||!Number.isFinite(location.longitude))throw new Error('Choose a location before searching.');
    const params=new URLSearchParams({latitude:String(location.latitude),longitude:String(location.longitude),radius_m:String(Number(radius))});
    const path=type==='job'?`/jobs/discover?${params}`:`/gyms/discover?${params}${minPrice?`&min_price=${encodeURIComponent(minPrice)}`:''}${maxPrice?`&max_price=${encodeURIComponent(maxPrice)}`:''}${facilities.split(',').map(v=>v.trim()).filter(Boolean).map(v=>'&facilities='+encodeURIComponent(v)).join('')}`;
    const result=await request(path);setItems(result);setSelected(null);
  }
  const sorted=[...items].sort((a,b)=>sort==='name'?String(a.gym_name||a.name||a.title).localeCompare(String(b.gym_name||b.name||b.title)):sort==='price'?(a.starting_price??Infinity)-(b.starting_price??Infinity):a.distance_m-b.distance_m);
  const detail=selected;
  return <>
    <Text style={styles.heading}>{type==='job'?'Find Jobs':'Find Gyms'}</Text>
    <Card title="Search nearby"><LocationPicker value={location} onChange={setLocation} request={request} label="Search by address, area, or city"/>
      <Text style={styles.label}>Search radius</Text><View style={styles.row}>{[[100,'100 m'],[500,'500 m'],[1000,'1 km'],[2000,'2 km'],[5000,'5 km'],[10000,'10 km']].map(([value,label])=><Button key={value} label={label} secondary={Number(radius)!==value||custom} onPress={()=>{setRadius(String(value));setCustom(false);}}/>)}
        <Button label="Custom" secondary={!custom} onPress={()=>setCustom(true)}/></View>
      {custom&&<Field label="Custom radius (meters)" value={radius} onChangeText={setRadius} keyboardType="number-pad"/>}
      {type==='membership'&&<><View style={styles.row}><Field label="Minimum plan price" value={minPrice} onChangeText={setMinPrice} keyboardType="decimal-pad"/><Field label="Maximum plan price" value={maxPrice} onChangeText={setMaxPrice} keyboardType="decimal-pad"/></View><Field label="Required facilities, comma separated" value={facilities} onChangeText={setFacilities}/></>}
      <Button label="Search this area" disabled={action.busy||!location} onPress={()=>action.run(load)}/>
      <Notice {...action}/>
    </Card>
    {detail&&<Card title={detail.title||detail.gym_name||detail.name}>
      {detail.images?.[0]&&<Image source={{uri:detail.images[0]}} style={styles.gymImage} accessibilityLabel="Gym photo"/>}
      <Text style={styles.label}>{detail.address||detail.city||detail.gym_name} · {detail.distance_m>=1000?(detail.distance_m/1000).toFixed(1)+' km':detail.distance_m+' m'}</Text>
      {type==='membership'?<>
        {!!detail.contact&&<Text style={styles.body}>Contact · {detail.contact}</Text>}
        {!!detail.facilities?.length&&<Text style={styles.body}>Facilities · {detail.facilities.join(', ')}</Text>}
        {detail.membership_plans?.map(plan=><View key={plan.id} style={styles.record}><Text style={styles.label}>{plan.name} · {plan.price} · {plan.duration_days} days</Text><Text style={styles.body}>{plan.description}{plan.benefits?' · '+plan.benefits:''}</Text>
          <Button label={selectedPlan===plan.id?'Selected · request this plan':'Select plan'} secondary={selectedPlan!==plan.id} onPress={()=>setSelectedPlan(plan.id)}/></View>)}
        <Button label="Request membership" disabled={action.busy} onPress={()=>action.run(async()=>{await request(`/gyms/${detail.id}/requests`,'POST',{membership_id:selectedPlan});setSelected(null);setSelectedPlan(null);},'Membership request sent.')} />
      </>:<><Text style={styles.body}>{Object.entries(detail.details||{}).map(([key,value])=>`${key}: ${Array.isArray(value)?value.join(', '):String(value)}`).join('\n')}</Text>
        <Button label="Apply for position" disabled={action.busy} onPress={()=>action.run(()=>request(`/ads/${detail.id}/apply`,'POST'),'Application submitted.')}/></>}
      <Button label="Close details" secondary onPress={()=>setSelected(null)}/>
    </Card>}
    <View style={styles.row}><Button label={view==='list'?'List view · selected':'List view'} secondary={view!=='list'} onPress={()=>setView('list')}/><Button label={view==='map'?'Map view · selected':'Map view'} secondary={view!=='map'} onPress={()=>setView('map')}/>
      <Button label={sort==='distance'?'Nearest first':'Sort by distance'} secondary={sort!=='distance'} onPress={()=>setSort('distance')}/>{type==='membership'&&<Button label="Sort by price" secondary={sort!=='price'} onPress={()=>setSort('price')}/>}</View>
    {view==='map'&&location&&<MapView style={styles.map} initialRegion={{latitude:location.latitude,longitude:location.longitude,latitudeDelta:0.1,longitudeDelta:0.1}} region={{latitude:location.latitude,longitude:location.longitude,latitudeDelta:0.1,longitudeDelta:0.1}}>
      {sorted.filter(item=>item.location_lat!=null).map(item=><Marker key={item.id} coordinate={{latitude:item.location_lat,longitude:item.location_lon}} onPress={()=>setSelected(item)}><Callout><Text>{item.gym_name||item.name||item.title}</Text></Callout></Marker>)}
    </MapView>}
    {view==='list'&&<>{!sorted.length&&!action.busy&&<Text style={styles.body}>{location?'No listings found in this radius. Try a larger radius or another location.':'Select a location and search to see nearby listings.'}</Text>}
      {sorted.map(item=><Pressable key={item.id} accessibilityRole="button" onPress={()=>{setSelected(item);setSelectedPlan(null);}} style={styles.compactCard}>
        {type==='membership'&&item.images?.[0]&&<Image source={{uri:item.images[0]}} style={styles.listImage} accessibilityLabel="Gym photo"/>}
        <View style={styles.resultCopy}><Text style={styles.label}>{item.gym_name||item.name||item.title}</Text><Text style={styles.body}>{item.address||item.city||''} · {item.distance_m>=1000?(item.distance_m/1000).toFixed(1)+' km':item.distance_m+' m'}</Text>
          {type==='membership'&&<Text style={styles.body}>{item.starting_price!=null?'Plans from '+item.starting_price:'No active plans'} · {(item.facilities||[]).join(', ')}</Text>}</View>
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
  const [tags,setTags]=useState(''); const [instructions,setInstructions]=useState(''); const [schedule,setSchedule]=useState('{}'); const [search,setSearch]=useState(''); const [editing,setEditing]=useState(null);const [categories,setCategories]=useState([]);const [categoryName,setCategoryName]=useState('');const [renameFrom,setRenameFrom]=useState(null);const [filterCategory,setFilterCategory]=useState('');const [filterDifficulty,setFilterDifficulty]=useState('');const [filterTag,setFilterTag]=useState('');const [preview,setPreview]=useState(null);const [openActions,setOpenActions]=useState(null); const action = useAction();
  const load = () => Promise.all([request('/templates'),request('/template-categories')]).then(([saved,cats])=>{setItems(saved);setCategories(cats);});
  useEffect(() => { action.run(load); }, [request]);
  return <><Text style={styles.heading}>Training Plan Templates</Text>
    <Card title={editing?'Edit template':'Create a template'}><Field label="Plan name" value={name} onChangeText={setName} /><Field label="Category" value={category} onChangeText={setCategory} />
      <View style={styles.row}>{categories.map(item=><Button key={item} label={item} secondary={category!==item} onPress={()=>setCategory(item)}/>)}</View>
      <Field label="Description" value={description} onChangeText={setDescription} multiline /><Text style={styles.label}>Difficulty</Text><View style={styles.row}>{['Beginner','Intermediate','Advanced'].map(level=><Button key={level} label={level} secondary={difficulty!==level} onPress={()=>setDifficulty(level)}/>)}</View>
      <Field label="Tags, separated by commas" value={tags} onChangeText={setTags} /><Field label="Duration in days" value={duration} onChangeText={setDuration} keyboardType="number-pad" />
      <Field label="Day-wise schedule (JSON)" value={schedule} onChangeText={setSchedule} multiline placeholder='{"Day 1":{"workout":[],"diet":[]}}' />
      <Field label="Additional instructions" value={instructions} onChangeText={setInstructions} multiline />
      <Button label={editing ? 'Save template changes' : 'Create template'} disabled={action.busy || !name.trim()} onPress={() => action.run(async () => {
        let scheduleObject;try{scheduleObject=JSON.parse(schedule||'{}');}catch{throw new Error('Enter a valid JSON schedule.');}
        const data={name,category,description,difficulty,tags:tags.split(',').map(v=>v.trim()).filter(Boolean),duration_days:Number(duration),schedule:scheduleObject,instructions};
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
      <Button label={preview===item.id?'Hide preview':'Preview'} secondary onPress={()=>setPreview(preview===item.id?null:item.id)}/>{preview===item.id&&<Text style={styles.body}>{JSON.stringify(item.schedule,null,2)}{item.instructions?'\n'+item.instructions:''}</Text>}
      <Button label={openActions===item.id?'Close actions':'⋯ Template actions'} secondary onPress={()=>setOpenActions(openActions===item.id?null:item.id)}/>
      {openActions===item.id&&<View style={styles.row}><Button label="Edit" secondary onPress={() => {setEditing(item.id);setName(item.name);setCategory(item.category);setDescription(item.description);setDifficulty(item.difficulty);setTags((item.tags||[]).join(', '));setDuration(String(item.duration_days));setSchedule(JSON.stringify(item.schedule,null,2));setInstructions(item.instructions||'');}} />
      <Button label="Duplicate" secondary onPress={() => action.run(async () => { await request('/templates','POST',{...item,id:undefined,name:item.name+' copy'}); await load(); },'Template duplicated.')} />
      <Button label="Archive" secondary onPress={() => Alert.alert('Archive template?','The template will be hidden from your library. Existing assigned plans will remain.',[{text:'Cancel',style:'cancel'},{text:'Archive',style:'destructive',onPress:()=>action.run(async () => { await request(`/templates/${item.id}`,'DELETE'); await load(); },'Template archived.')}])} /></View>}</Card>)}
    {!items.length && !action.busy && <Text style={styles.body}>No templates yet.</Text>}
  </>;
}

function AssignedPlanList({ request, traineeId }) {
  const [plans, setPlans] = useState([]); const action = useAction();
  const load = () => request(`/trainees/${traineeId}/assigned-plans`).then(setPlans);
  useEffect(() => { action.run(load); }, [request, traineeId]);
  return <><Text style={styles.heading}>My Workout and Diet Plans</Text><Notice {...action} />
    {!plans.length && !action.busy && <Text style={styles.body}>No training plan has been assigned yet.</Text>}
    {plans.map(plan => <Card key={plan.id} title={plan.name}><Text style={styles.body}>{plan.instructions}</Text>
      {Object.entries(plan.schedule || {}).map(([day, schedule]) => <View key={day} style={styles.record}><Text style={styles.label}>{day}</Text>
        {typeof schedule==='string'?<Text style={styles.body}>{schedule}</Text>:schedule?.rest_day?<Text style={styles.body}>Rest day</Text>:<>
          {(Array.isArray(schedule?.workout)?schedule.workout:schedule?.workout?[schedule.workout]:[]).map((item,index)=><Text key={'w'+index} style={styles.body}>Workout · {typeof item==='string'?item:[item.exercise||item.name,item.sets&&`${item.sets} sets`,item.reps&&`${item.reps} reps`,item.weight&&item.weight,item.duration&&`${item.duration} min`,item.instructions].filter(Boolean).join(' · ')}</Text>)}
          {(Array.isArray(schedule?.diet)?schedule.diet:schedule?.diet?[schedule.diet]:[]).map((item,index)=><Text key={'d'+index} style={styles.body}>Meal · {typeof item==='string'?item:[item.meal_type||item.type,item.food||item.items,item.quantity,item.unit,item.instructions].filter(Boolean).join(' · ')}</Text>)}
          {!schedule?.workout?.length&&!schedule?.diet?.length&&<Text style={styles.body}>{JSON.stringify(schedule)}</Text>}
        </>}</View>)}
    </Card>)}
  </>;
}

function TemplateAssigner({request,traineeId}) {
  const [templates,setTemplates]=useState([]);const [plans,setPlans]=useState([]);const [selected,setSelected]=useState(null);const [editing,setEditing]=useState(null);const [name,setName]=useState('');const [schedule,setSchedule]=useState('{}');const [instructions,setInstructions]=useState('');const action=useAction();
  const load=()=>Promise.all([request('/templates'),request(`/trainees/${traineeId}/assigned-plans`)]).then(([saved,assigned])=>{setTemplates(saved);setPlans(assigned);});
  useEffect(()=>{action.run(load);},[request,traineeId]);
  return <><Card title={editing?'Edit assigned plan':'Assign a training plan'}><Text style={styles.body}>Choose a private template or create a new plan. Each assigned copy is independent.</Text>
    {!editing&&templates.map(item=><Button key={item.id} label={item.name+(selected===item.id?' · selected':'')} secondary={selected!==item.id} onPress={()=>{setSelected(item.id);setName(item.name);setSchedule(JSON.stringify(item.schedule||{},null,2));setInstructions(item.instructions||'');}} />)}
    <Field label="Assigned plan name" value={name} onChangeText={setName} /><Field label="Customize day-wise schedule (JSON)" value={schedule} onChangeText={setSchedule} multiline />
    <Field label="Additional instructions" value={instructions} onChangeText={setInstructions} multiline/>
    <Button label={editing?'Save assigned plan':'Assign plan copy'} disabled={action.busy||!name.trim()} onPress={()=>action.run(async()=>{let parsed;try{parsed=JSON.parse(schedule||'{}');}catch{throw new Error('Enter a valid JSON schedule.');}const data={name,schedule:parsed,instructions,template_id:selected};await request(editing?`/trainees/${traineeId}/assigned-plans/${editing}`:`/trainees/${traineeId}/assigned-plans`,editing?'PUT':'POST',data);setName('');setSchedule('{}');setInstructions('');setSelected(null);setEditing(null);await load();},editing?'Assigned plan updated.':'Plan assigned.')} />
    {editing&&<Button label="Cancel editing" secondary onPress={()=>{setEditing(null);setName('');setSchedule('{}');setInstructions('');}}/>}<Notice {...action}/>
  </Card>
  <Card title="Assigned plans">{!plans.length&&!action.busy&&<Text style={styles.body}>No plans assigned yet.</Text>}{plans.map(plan=><View key={plan.id} style={styles.record}><Text style={styles.label}>{plan.name}</Text><View style={styles.row}><Button label="Edit" secondary onPress={()=>{setEditing(plan.id);setName(plan.name);setSchedule(JSON.stringify(plan.schedule||{},null,2));setInstructions(plan.instructions||'');}}/><Button label="Remove" secondary onPress={()=>Alert.alert('Remove assigned plan?','The assigned copy will be archived. Workout history will stay available.',[{text:'Cancel',style:'cancel'},{text:'Remove',style:'destructive',onPress:()=>action.run(async()=>{await request(`/trainees/${traineeId}/assigned-plans/${plan.id}`,'DELETE');await load();},'Plan removed.')}])}/></View></View>)}</Card></>;
}

function ProfilePanel({ user, request, onSaved, onSignOut, signingOut }) {
  const [name,setName]=useState(user.name);const [details,setDetails]=useState(user.details||'');const action=useAction();
  return <Card title="My Profile"><Field label="Full name" value={name} onChangeText={setName} /><Text style={styles.body}>{user.email}</Text>
    <Field label="Profile details" value={details} onChangeText={setDetails} multiline />
    <Text style={styles.body}>{user.gym_id ? 'Associated with a gym' : 'Independent account · no gym joined'}</Text>
    {user.member_code && <Text style={styles.body}>Member code · {user.member_code}</Text>}
    <Notice {...action}/><Button label="Save profile" disabled={action.busy||!name.trim()} onPress={()=>action.run(async()=>{const result=await request('/me/profile','PUT',{name,details});onSaved({...user,...result});},'Profile updated.')} />
    <Button label="Sign out" secondary disabled={signingOut} onPress={onSignOut}/></Card>;
}

function AssociationPanel({request,kind}) {
  const [data,setData]=useState(null);const action=useAction();
  useEffect(()=>{action.run(()=>request('/me/association').then(setData));},[request]);
  if(kind==='gym')return <Card title="My Gym"><Notice {...action}/>{data?.gym?<><Text style={styles.body}>{data.gym.name}</Text><Text style={styles.body}>Your account is associated with this gym.</Text></>:!action.busy&&<Text style={styles.body}>You have not joined a gym yet. Find a gym to submit a membership request.</Text>}</Card>;
  return <Card title="My Trainer"><Notice {...action}/>{data?.trainer?<><Text style={styles.body}>{data.trainer.name}</Text><Text style={styles.body}>{data.trainer.email}</Text></>:!action.busy&&<Text style={styles.body}>No trainer has been assigned yet.</Text>}</Card>;
}

function GymProfileManager({request}) {
  const [gym,setGym]=useState(null);const [location,setLocation]=useState(null);const [facilities,setFacilities]=useState('');const [images,setImages]=useState('');const action=useAction();
  const load=async()=>{const result=await request('/my-gym');setGym(result);setLocation({latitude:result.latitude,longitude:result.longitude,address:result.address,city:result.city,state:result.state,postal_code:result.postal_code});setFacilities((result.facilities||[]).join(', '));setImages((result.images||[]).join('\n'));};
  useEffect(()=>{action.run(load);},[request]);
  if(!gym)return <Card title="Gym profile"><Notice {...action}/></Card>;
  return <Card title="Gym profile"><Field label="Gym name" value={gym.name} onChangeText={name=>setGym({...gym,name})}/>
    <LocationPicker value={location} onChange={setLocation} request={request} showAddressFields/>
    <Field label="Contact information" value={gym.contact||''} onChangeText={contact=>setGym({...gym,contact})}/>
    <Field label="Facilities, separated by commas" value={facilities} onChangeText={setFacilities} placeholder="Weights, showers, sauna"/>
    <Field label="Gym image URLs, one per line" value={images} onChangeText={setImages} multiline/>
    <Button label={gym.active?'Gym active · tap to deactivate':'Gym inactive · tap to activate'} secondary={!gym.active} onPress={()=>setGym({...gym,active:!gym.active})}/>
    <Button label={gym.discoverable?'Visible in gym discovery · tap to hide':'Hidden from discovery · tap to show'} secondary={!gym.discoverable} onPress={()=>setGym({...gym,discoverable:!gym.discoverable})}/>
    <Notice {...action}/><Button label="Save gym profile" disabled={action.busy||!location?.address||!location?.city} onPress={()=>action.run(async()=>{
      const saved=await request('/my-gym','PUT',{gym_name:gym.name,latitude:location.latitude,longitude:location.longitude,address:location.address,city:location.city,state:location.state||'',postal_code:location.postal_code||'',contact:gym.contact||'',facilities:facilities.split(',').map(v=>v.trim()).filter(Boolean),images:images.split('\n').map(v=>v.trim()).filter(Boolean),active:gym.active,discoverable:gym.discoverable});setGym(saved);setLocation({latitude:saved.latitude,longitude:saved.longitude,address:saved.address,city:saved.city,state:saved.state,postal_code:saved.postal_code});
    },'Gym profile saved.')}/>
  </Card>;
}

function OwnerAds({ request }) {
  const [items,setItems]=useState([]); const [title,setTitle]=useState('');const [gender,setGender]=useState('any');const [qualifications,setQualifications]=useState('');const [experience,setExperience]=useState('');const [salary,setSalary]=useState('');const [employmentType,setEmploymentType]=useState('Full-time');const [description,setDescription]=useState('');const [contact,setContact]=useState(''); const [status,setStatus]=useState('open'); const [editing,setEditing]=useState(null);const [openActions,setOpenActions]=useState(null); const action=useAction();
  const load=()=>request('/owner/ads').then(setItems); useEffect(()=>{action.run(load);},[request]);
  return <><Card title={editing?'Edit trainer job':'Create trainer job'}>
    <Field label="Job title" value={title} onChangeText={setTitle} />
    <Text style={styles.label}>Gender requirement</Text><View style={styles.row}>{[['male','Male'],['female','Female'],['any','Any']].map(([value,label])=><Button key={value} label={label} secondary={gender!==value} onPress={()=>setGender(value)}/>)}</View>
    <Field label="Required qualifications" value={qualifications} onChangeText={setQualifications} multiline/><Field label="Experience requirements" value={experience} onChangeText={setExperience}/><Field label="Salary or range" value={salary} onChangeText={setSalary}/><Field label="Employment type" value={employmentType} onChangeText={setEmploymentType}/><Field label="Job description" value={description} onChangeText={setDescription} multiline/><Field label="Contact information" value={contact} onChangeText={setContact}/>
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

export function GymMate({ variant, apiUrl }) {
  const [session, setSession] = useState(null);
  const [tab, setTab] = useState('plan');
  const [page, setPage] = useState('home');
  const [menuOpen, setMenuOpen] = useState(false);
  const signOut = useAction();
  const token = session?.token;
  const base = (apiUrl || (Platform.OS === 'android'
    ? 'http://10.0.2.2:8000' : 'http://localhost:8000')).replace(/\/$/, '');

  const request = React.useCallback(async (path, method = 'GET', body, auth = token) => {
    const headers = { Accept: 'application/json' };
    if (auth) headers.Authorization = 'Bearer ' + auth;
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch(base + path, { method, headers, body: JSON.stringify(body) });
    } catch {
      throw new Error('Unable to reach Gym Mate. Check the API address and connection.');
    }
    if (response.status === 204) return null;
    const result = await response.json();
    if (!response.ok) {
      if (response.status === 401 && token) setSession(null);
      const detail = result.detail;
      throw new Error(Array.isArray(detail)
        ? detail.map(issue => issue.loc.slice(1).join('.') + ' · ' + issue.msg).join('\n')
        : detail || 'Request failed. Try again.');
    }
    return result;
  }, [base, token]);

  const ownerPages=[['home','Dashboard'],['gym','My gym'],['trainers','Trainers'],['trainees','Trainees'],['profiles','Add member'],['forms','Forms'],['memberships','Memberships'],['ads','Jobs'],['requests','Requests']];
  const trainerPages=[['home','Home'],['profile','My profile'],...(session?.user.gym_id?[['gym','My gym'],['trainees','My trainees'],['plans','Workout and diet management']]:[]),['templates','Training plan templates'],['jobs','Find jobs'],['applications','My applications'],['settings','Settings']];
  const traineePages=[['home','Home'],['profile','My profile'],...(session?.user.gym_id?[['gym','My gym'],['trainer','My trainer'],['assigned','My workout and diet plans']]:[]),['gyms','Find gyms'],['applications','Membership requests'],['settings','Settings']];
  const navigation=session?.user.role==='owner'?ownerPages:session?.user.role==='trainer'?trainerPages:traineePages;
  const pageTitle=page==='home'?(session?.user.role==='owner'?'Dashboard':session?.user.role==='trainee'?(tab==='progress'?'Progress':'Today'):'My trainees'):
    (navigation?.find(item=>item[0]===page)?.[1]||page);
  async function doSignOut(){await signOut.run(async()=>{await request('/logout','POST');setSession(null);setTab('plan');setPage('home');setMenuOpen(false);});}

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.screen}>
        <StatusBar barStyle="light-content" />
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          {(!session||session.user.form_complete===false)&&<View style={styles.brand}>
            <Text style={styles.product}>Gym Mate</Text>
            <Text style={styles.subtitle}>{variant === 'trainer' ? 'Trainer workspace' : 'Trainee app'}</Text>
          </View>}
          {!session ? <Login request={request} variant={variant} onLogin={setSession} /> : session.user.form_complete === false ? (
            <FirstLoginForm request={request} session={session} onComplete={setSession} />
          ) : (
            <>
              <View style={styles.topbar}>
                <Pressable accessibilityRole="button" accessibilityLabel="Open navigation" onPress={()=>setMenuOpen(true)} style={styles.iconButton}><Text style={styles.iconText}>☰</Text></Pressable>
                <Text accessibilityRole="header" numberOfLines={1} style={styles.topTitle}>{pageTitle}</Text>
                <Pressable accessibilityRole="button" accessibilityLabel="Open profile" onPress={()=>setPage('profile')} style={styles.avatar}><Text style={styles.avatarText}>{session.user.name?.slice(0,1)?.toUpperCase()||'◉'}</Text></Pressable>
              </View>
              <Notice {...signOut} />
              <NavigationDrawer visible={menuOpen} onClose={()=>setMenuOpen(false)} items={navigation||[]} active={page} onSelect={key=>{setPage(key);setMenuOpen(false);if(key==='home')setTab('plan');}} />
              {session.user.role === 'owner' ? page==='profile' ? <ProfilePanel user={session.user} request={request} onSaved={user=>setSession(current=>({...current,user}))} onSignOut={doSignOut} signingOut={signOut.busy} /> : <OwnerDashboard request={request} page={page==='home'?'trainees':page} setPage={setPage} /> : page === 'profile' ? <ProfilePanel user={session.user} request={request} onSaved={user=>setSession(current=>({...current,user}))} onSignOut={doSignOut} signingOut={signOut.busy} />
                : page === 'jobs' || page === 'gyms' ? <Discovery request={request} type={page === 'jobs' ? 'job' : 'membership'} />
                : page === 'applications' ? <Applications request={request} role={session.user.role} />
                : page === 'templates' ? <TemplateManager request={request} />
                : page === 'trainees' || page === 'plans' ? <MemberList request={request} owner={false} />
                : page === 'gym' ? <AssociationPanel request={request} kind="gym" />
                : page === 'trainer' ? <AssociationPanel request={request} kind="trainer" />
                : page === 'assigned' ? <AssignedPlanList request={request} traineeId={session.user.id} />
                : page === 'settings' ? <Card title="Settings"><Text style={styles.body}>Account settings</Text></Card>
                : session.user.role === 'trainee' ? (
                <>
                  <View style={styles.row}>
                    <Button label="Daily plan" secondary={tab !== 'plan'} onPress={() => setTab('plan')} />
                    <Button label="Progress" secondary={tab !== 'progress'} onPress={() => setTab('progress')} />
                  </View>
                  {tab === 'plan' ? <DailyPlan request={request} traineeId={session.user.id} />
                    : <History request={request} traineeId={session.user.id} canLog />}
                </>
              ) : <MemberList request={request} owner={false} />}
            </>
          )}
        </ScrollView>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: palette.background },
  content: { width: '100%', maxWidth: 620, alignSelf: 'center', padding: 22, paddingBottom: 44, gap: 16 },
  brand: { marginVertical: 12, gap: 4 },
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
