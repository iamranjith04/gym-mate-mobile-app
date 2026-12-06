import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator, Alert, Platform, Pressable, ScrollView, StatusBar, StyleSheet,
  Text, TextInput, View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';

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
        ? gymRegister ? { ...credentials, name, gym_name: gym } : { ...credentials, name, role: variant }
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
        </>
      )}
      <Field label="Email" value={email} onChangeText={setEmail}
        autoCapitalize="none" keyboardType="email-address" autoComplete="email" />
      <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry />
      <Notice busy={busy} error={error} />
      <Button label={registering ? (gymRegister ? 'Create gym account' : 'Create account') : 'Sign in'} onPress={submit} disabled={busy} />
      <Button label={registering ? 'Back to sign in' : `Create ${variant} account`} secondary disabled={busy}
        onPress={() => { setRegistering(!registering); setGymRegister(false); setError(''); }} />
      {variant === 'trainer' && <Button label="Register a gym" secondary disabled={busy}
        onPress={() => { setRegistering(true); setGymRegister(true); setError(''); }} />}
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
        {memberships.map(plan => <Button key={plan.id}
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

function OwnerDashboard({ request }) {
  const [page, setPage] = useState('trainees');
  const [members, setMembers] = useState([]);
  const [membershipPlans, setMembershipPlans] = useState([]);
  const action = useAction();
  const load = () => Promise.all([request('/members'), request('/memberships')]).then(([items, plans]) => {
    setMembers(items); setMembershipPlans(plans);
  });
  useEffect(() => { action.run(load); }, [request]);
  const trainers = members.filter(member => member.role === 'trainer');
  const trainees = members.filter(member => member.role === 'trainee');
  const title = { trainers: 'Trainers', trainees: 'Trainees', profiles: 'Create profile', forms: 'Form builder', memberships: 'Gym memberships', ads: 'Gym discovery listings', requests: 'Requests' }[page];

  return <>
    <View style={styles.row}>
      {Object.entries({ trainers: 'Trainers', trainees: 'Trainees', profiles: 'Add member', forms: 'Forms', memberships: 'Memberships', ads: 'Advertisements', requests: 'Requests' }).map(([key, label]) =>
        <Button key={key} label={label} secondary={page !== key} onPress={() => setPage(key)} />)}
    </View>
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
      </Card>)}
      {(page === 'trainers' ? trainers : trainees).length === 0 && !action.busy && <Text style={styles.body}>No {page} yet. Use Add member to create the first profile.</Text>}
    </> : page === 'ads' ? <OwnerAds request={request} /> : page === 'requests' ? <OwnerRequests request={request} /> : page === 'profiles' ? <MemberForm request={request} trainers={trainers} onAdded={member => {
      setMembers(current => [...current, member]); setPage(member.role === 'trainer' ? 'trainers' : 'trainees');
    }} /> : page === 'forms' ? <FormBuilder request={request} /> : <MembershipBuilder request={request} />}
  </>;
}

function FormBuilder({ request }) {
  const [name, setName] = useState('');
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
    const id = 'field_' + Date.now().toString(36);
    setFields(items => [...items, { id, label: label.trim(), type, required,
      options: ['choice', 'multichoice'].includes(type) ? options.split(',').map(value => value.trim()).filter(Boolean) : [], placeholder: '' }]);
    setLabel(''); setOptions('');
  }
  return <>
    <Card title="Build a first-login form">
      <Text style={styles.body}>Choose who completes the form, add fields, and mark required answers. Assign the saved form when creating a member.</Text>
      <Field label="Form name" value={name} onChangeText={setName} placeholder="e.g. Training profile" />
      <View style={styles.row}>{['trainer', 'trainee'].map(value => <Button key={value} label={value === 'trainer' ? 'For trainers' : 'For trainees'} secondary={role !== value} onPress={() => setRole(value)} />)}</View>
      <Field label="Question or detail label" value={label} onChangeText={setLabel} placeholder="e.g. Emergency contact" />
      <Text style={styles.label}>Answer type</Text>
      <View style={styles.row}>{[['text','Short answer'],['textarea','Long answer'],['number','Number'],['date','Date'],['choice','Choose one'],['multichoice','Choose many']].map(([value,title]) => <Button key={value} label={title} secondary={type !== value} onPress={() => setType(value)} />)}</View>
      {['choice','multichoice'].includes(type) && <Field label="Choices, separated by commas" value={options} onChangeText={setOptions} placeholder="Beginner, Intermediate, Advanced" />}
      <Button label={required ? 'Required · tap to make optional' : 'Optional · tap to make required'} secondary={!required} onPress={() => setRequired(value => !value)} />
      <Button label="Add question" onPress={addField} />
      {fields.map((field, index) => <View key={field.id} style={styles.record}><Text style={styles.label}>{index + 1}. {field.label} · {field.type} · {field.required ? 'required' : 'optional'}</Text><Button label="Remove" secondary onPress={() => setFields(items => items.filter(item => item.id !== field.id))} /></View>)}
      <Notice {...action} />
      <Button label="Save form" disabled={action.busy || !name.trim() || fields.length === 0} onPress={() => action.run(async () => {
        await request('/forms', 'POST', { name: name.trim(), role, fields });
        setName(''); setFields([]); await load();
      }, 'Form saved.')} />
    </Card>
    <Card title="Saved forms">{forms.length ? forms.map(form => <Text key={form.id} style={styles.body}>{form.name} · {form.role} · {form.fields.length} questions</Text>) : <Text style={styles.body}>No forms created yet.</Text>}</Card>
  </>;
}

function MembershipBuilder({ request }) {
  const [name, setName] = useState(''); const [duration, setDuration] = useState('30');
  const [price, setPrice] = useState(''); const [description, setDescription] = useState('');
  const [plans, setPlans] = useState([]); const action = useAction();
  const load = () => request('/memberships').then(setPlans);
  useEffect(() => { action.run(load); }, [request]);
  return <>
    <Card title="Add a membership plan"><Field label="Plan name" value={name} onChangeText={setName} placeholder="Monthly" />
      <Field label="Duration (days)" value={duration} onChangeText={setDuration} keyboardType="number-pad" />
      <Field label="Price" value={price} onChangeText={setPrice} keyboardType="decimal-pad" />
      <Field label="What is included" value={description} onChangeText={setDescription} multiline />
      <Notice {...action} /><Button label="Save membership" disabled={action.busy || !name.trim() || !price.trim()} onPress={() => action.run(async () => {
        await request('/memberships', 'POST', { name: name.trim(), duration_days: Number(duration), price: Number(price), description });
        setName(''); setPrice(''); setDescription(''); await load();
      }, 'Membership saved.')} />
    </Card>
    <Card title="Available memberships">{plans.length ? plans.map(plan => <View key={plan.id} style={styles.record}><Text style={styles.label}>{plan.name} · {plan.duration_days} days · {plan.price}</Text>{!!plan.description && <Text style={styles.body}>{plan.description}</Text>}</View>) : <Text style={styles.body}>No membership plans yet.</Text>}</Card>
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
  const [ads, setAds] = useState([]); const [search, setSearch] = useState(''); const action = useAction();
  const load = () => request('/ads?type=' + type).then(setAds);
  useEffect(() => { action.run(load); }, [request, type]);
  const visible = ads.filter(ad => `${ad.title} ${ad.gym_name} ${JSON.stringify(ad.details)}`.toLowerCase().includes(search.toLowerCase()));
  return <>
    <Text style={styles.heading}>{type === 'job' ? 'Find Jobs' : 'Find Gyms'}</Text>
    <Field label="Search by name, location, or details" value={search} onChangeText={setSearch} />
    <Notice {...action} />
    {!visible.length && !action.busy && <Text style={styles.body}>No published listings match your search yet.</Text>}
    {visible.map(ad => <Card key={ad.id} title={ad.title}><Text style={styles.label}>{ad.gym_name}</Text>
      <Text style={styles.body}>{Object.entries(ad.details || {}).map(([key,value]) => `${key}: ${Array.isArray(value) ? value.join(', ') : String(value)}`).join('\n')}</Text>
      <Button label={type === 'job' ? 'Apply for position' : 'Request membership'} disabled={action.busy} onPress={() => action.run(() => request(`/ads/${ad.id}/apply`, 'POST'), 'Request submitted.')} />
    </Card>)}
  </>;
}

function Applications({ request }) {
  const [items, setItems] = useState([]); const action = useAction();
  const load = () => request('/applications').then(setItems);
  useEffect(() => { action.run(load); }, [request]);
  return <><Text style={styles.heading}>My Applications</Text><Notice {...action} />
    {!items.length && !action.busy && <Text style={styles.body}>You have not submitted any requests yet.</Text>}
    {items.map(item => <Card key={item.id} title={item.title}><Text style={styles.body}>{item.gym_name} · {item.status}</Text></Card>)}
  </>;
}

function TemplateManager({ request }) {
  const [items, setItems] = useState([]); const [name, setName] = useState(''); const [category, setCategory] = useState('General Fitness');
  const [duration,setDuration]=useState('7'); const [difficulty,setDifficulty]=useState('Beginner'); const [description,setDescription]=useState('');
  const [tags,setTags]=useState(''); const [instructions,setInstructions]=useState(''); const [schedule,setSchedule]=useState('{}'); const [search,setSearch]=useState(''); const [editing,setEditing]=useState(null); const action = useAction();
  const load = () => request('/templates').then(setItems);
  useEffect(() => { action.run(load); }, [request]);
  return <><Text style={styles.heading}>Training Plan Templates</Text>
    <Card title="Create a template"><Field label="Plan name" value={name} onChangeText={setName} /><Field label="Category" value={category} onChangeText={setCategory} />
      <Field label="Description" value={description} onChangeText={setDescription} multiline /><Field label="Difficulty" value={difficulty} onChangeText={setDifficulty} placeholder="Beginner, Intermediate, or Advanced" />
      <Field label="Tags, separated by commas" value={tags} onChangeText={setTags} /><Field label="Duration in days" value={duration} onChangeText={setDuration} keyboardType="number-pad" />
      <Field label="Day-wise schedule (JSON)" value={schedule} onChangeText={setSchedule} multiline placeholder='{"Day 1":{"workout":[],"diet":[]}}' />
      <Field label="Additional instructions" value={instructions} onChangeText={setInstructions} multiline />
      <Button label={editing ? 'Save template changes' : 'Create template'} disabled={action.busy || !name.trim()} onPress={() => action.run(async () => {
        let scheduleObject;try{scheduleObject=JSON.parse(schedule||'{}');}catch{throw new Error('Enter a valid JSON schedule.');}
        const data={name,category,description,difficulty,tags:tags.split(',').map(v=>v.trim()).filter(Boolean),duration_days:Number(duration),schedule:scheduleObject,instructions};
        await request(editing ? `/templates/${editing}` : '/templates',editing ? 'PUT' : 'POST',data); setName('');setEditing(null); await load();
      },editing?'Template updated.':'Template created.')} /></Card>
    <Field label="Search templates" value={search} onChangeText={setSearch} />
    <Notice {...action} />
    {items.filter(item=>`${item.name} ${item.category} ${(item.tags||[]).join(' ')}`.toLowerCase().includes(search.toLowerCase())).map(item => <Card key={item.id} title={item.name}><Text style={styles.body}>{item.category} · {item.difficulty} · {item.duration_days} days</Text>
      <Text style={styles.body}>{item.description}</Text><Text style={styles.body}>Tags · {(item.tags||[]).join(', ')||'None'}</Text>
      <Button label="Edit template" secondary onPress={() => {setEditing(item.id);setName(item.name);setCategory(item.category);setDescription(item.description);setDifficulty(item.difficulty);setTags((item.tags||[]).join(', '));setDuration(String(item.duration_days));setSchedule(JSON.stringify(item.schedule,null,2));setInstructions(item.instructions||'');}} />
      <Button label="Duplicate template" secondary onPress={() => action.run(async () => { await request('/templates','POST',{...item,id:undefined,name:item.name+' copy'}); await load(); },'Template duplicated.')} />
      <Button label="Archive template" secondary onPress={() => action.run(async () => { await request(`/templates/${item.id}`,'DELETE'); await load(); },'Template archived.')} /></Card>)}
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
        <Text style={styles.body}>{typeof schedule === 'string' ? schedule : JSON.stringify(schedule)}</Text></View>)}
    </Card>)}
  </>;
}

function TemplateAssigner({request,traineeId}) {
  const [templates,setTemplates]=useState([]);const [selected,setSelected]=useState(null);const [name,setName]=useState('');const [schedule,setSchedule]=useState('{}');const action=useAction();
  useEffect(()=>{request('/templates').then(setTemplates).catch(()=>{});},[request]);
  return <Card title="Assign a training plan"><Text style={styles.body}>Choose a private template or create a new plan for this trainee. The assigned copy is independent.</Text>
    {templates.map(item=><Button key={item.id} label={item.name+(selected===item.id?' · selected':'')} secondary={selected!==item.id} onPress={()=>{setSelected(item.id);setName(item.name);setSchedule(JSON.stringify(item.schedule||{},null,2));}} />)}
    <Field label="Assigned plan name" value={name} onChangeText={setName} /><Field label="Customize day-wise schedule (JSON)" value={schedule} onChangeText={setSchedule} multiline />
    <Button label="Assign plan copy" disabled={action.busy||!name.trim()} onPress={()=>action.run(async()=>{let parsed;try{parsed=JSON.parse(schedule||'{}');}catch{throw new Error('Enter a valid JSON schedule.');}await request(`/trainees/${traineeId}/assigned-plans`,'POST',{name,schedule:parsed,instructions:'',template_id:selected});setName('');setSchedule('{}');setSelected(null);},'Plan assigned.')} />
    <Notice {...action}/>
  </Card>;
}

function ProfilePanel({ user, request, onSaved }) {
  const [name,setName]=useState(user.name);const [details,setDetails]=useState(user.details||'');const action=useAction();
  return <Card title="My Profile"><Field label="Full name" value={name} onChangeText={setName} /><Text style={styles.body}>{user.email}</Text>
    <Field label="Profile details" value={details} onChangeText={setDetails} multiline />
    <Text style={styles.body}>{user.gym_id ? 'Associated with a gym' : 'Independent account · no gym joined'}</Text>
    {user.member_code && <Text style={styles.body}>Member code · {user.member_code}</Text>}
    <Notice {...action}/><Button label="Save profile" disabled={action.busy||!name.trim()} onPress={()=>action.run(async()=>{const result=await request('/me/profile','PUT',{name,details});onSaved({...user,...result});},'Profile updated.')} /></Card>;
}

function AssociationPanel({request,kind}) {
  const [data,setData]=useState(null);const action=useAction();
  useEffect(()=>{action.run(()=>request('/me/association').then(setData));},[request]);
  if(kind==='gym')return <Card title="My Gym"><Notice {...action}/>{data?.gym?<><Text style={styles.body}>{data.gym.name}</Text><Text style={styles.body}>Your account is associated with this gym.</Text></>:!action.busy&&<Text style={styles.body}>You have not joined a gym yet. Find a gym to submit a membership request.</Text>}</Card>;
  return <Card title="My Trainer"><Notice {...action}/>{data?.trainer?<><Text style={styles.body}>{data.trainer.name}</Text><Text style={styles.body}>{data.trainer.email}</Text></>:!action.busy&&<Text style={styles.body}>No trainer has been assigned yet.</Text>}</Card>;
}

function OwnerAds({ request }) {
  const [items,setItems]=useState([]); const [type,setType]=useState('job'); const [title,setTitle]=useState(''); const [details,setDetails]=useState(''); const action=useAction();
  const load=()=>request('/owner/ads').then(setItems); useEffect(()=>{action.run(load);},[request]);
  return <><Card title="Create an advertisement"><View style={styles.row}>{[['job','Trainer recruitment'],['membership','Gym membership']].map(([v,l])=><Button key={v} label={l} secondary={v!==type} onPress={()=>setType(v)} />)}</View>
    <Field label="Listing title" value={title} onChangeText={setTitle} /><Field label="Details (JSON object)" value={details} onChangeText={setDetails} multiline placeholder='{"location":"...","description":"..."}' />
    <Button label="Publish listing" disabled={action.busy||!title.trim()} onPress={()=>action.run(async()=>{let parsed;try{parsed=JSON.parse(details||'{}');}catch{throw new Error('Enter valid JSON for listing details.');}await request('/owner/ads','POST',{type,title,details:parsed,published:true});setTitle('');setDetails('');await load();},'Advertisement published.')} /></Card>
    <Notice {...action} />{items.map(ad=><Card key={ad.id} title={ad.title}><Text style={styles.body}>{ad.type} · {ad.published?'Published':'Unpublished'}</Text>
      <Button label={ad.published?'Unpublish':'Publish'} secondary onPress={()=>action.run(async()=>{await request(`/owner/ads/${ad.id}`,'PUT',{type:ad.type,title:ad.title,details:ad.details,published:!ad.published});await load();})} />
      <Button label="Delete listing" secondary onPress={()=>Alert.alert('Delete advertisement?','This listing and its requests will be removed.',[
        {text:'Cancel',style:'cancel'},{text:'Delete',style:'destructive',onPress:()=>action.run(async()=>{await request(`/owner/ads/${ad.id}`,'DELETE');await load();},'Listing deleted.')},
      ])} /></Card>)}</>;
}

function OwnerRequests({ request }) {
  const [items,setItems]=useState([]); const action=useAction(); const load=()=>request('/owner/applications').then(setItems); useEffect(()=>{action.run(load);},[request]);
  return <><Text style={styles.heading}>Applications and Membership Requests</Text><Notice {...action}/>
    {!items.length&&!action.busy&&<Text style={styles.body}>No requests yet.</Text>}{items.map(item=><Card key={item.id} title={item.applicant_name}><Text style={styles.body}>{item.title} · {item.kind} · {item.status}</Text>
      {item.status==='pending'&&<View style={styles.row}><Button label="Accept" onPress={()=>action.run(async()=>{await request(`/owner/applications/${item.id}`,'PUT',{status:'accepted'});await load();},'Request accepted.')} />
        <Button label="Reject" secondary onPress={()=>action.run(async()=>{await request(`/owner/applications/${item.id}`,'PUT',{status:'rejected'});await load();},'Request rejected.')} /></View>}</Card>)}</>;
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

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.screen}>
        <StatusBar barStyle="light-content" />
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          <View style={styles.brand}>
            <Text style={styles.product}>Gym Mate</Text>
            <Text style={styles.subtitle}>{variant === 'trainer' ? 'Trainer workspace' : 'Trainee app'}</Text>
          </View>
          {!session ? <Login request={request} variant={variant} onLogin={setSession} /> : session.user.form_complete === false ? (
            <FirstLoginForm request={request} session={session} onComplete={setSession} />
          ) : (
            <>
              <View style={styles.row}>
                <Text style={styles.label}>{session.user.name}</Text>
                {session.user.role !== 'owner' && <Button label="☰ Menu" secondary onPress={() => setMenuOpen(value => !value)} />}
                <Button label="Sign out" secondary disabled={signOut.busy} onPress={() => signOut.run(async () => {
                  await request('/logout', 'POST');
                  setSession(null);
                  setTab('plan');
                  setPage('home'); setMenuOpen(false);
                })} />
              </View>
              <Notice {...signOut} />
              {session.user.role !== 'owner' && menuOpen && <Card title="Navigation">
                {(session.user.role === 'trainer' ? [
                  ['profile','My Profile'], ...(session.user.gym_id ? [['gym','My Gym'],['trainees','My Trainees'],['plans','Workout and Diet Management']] : []),
                  ['templates','Training Plan Templates'],['jobs','Find Jobs'],['applications','My Applications'],['settings','Settings'],
                ] : [
                  ['profile','My Profile'], ...(session.user.gym_id ? [['gym','My Gym'],['trainer','My Trainer'],['assigned','My Workout and Diet Plans']] : []),
                  ['gyms','Find Gyms'],['applications','Membership Requests'],['settings','Settings'],
                ]).map(([key,label]) => <Button key={key} label={label} secondary onPress={() => { setPage(key); setMenuOpen(false); }} />)}
              </Card>}
              {session.user.role === 'owner' ? <OwnerDashboard request={request} /> : page === 'profile' ? <ProfilePanel user={session.user} request={request} onSaved={user=>setSession(current=>({...current,user}))} />
                : page === 'jobs' || page === 'gyms' ? <Discovery request={request} type={page === 'jobs' ? 'job' : 'membership'} />
                : page === 'applications' ? <Applications request={request} />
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
  button: { minHeight: 46, paddingHorizontal: 14, paddingVertical: 11, borderRadius: 10,
    backgroundColor: palette.accent, alignItems: 'center', justifyContent: 'center' },
  buttonText: { color: palette.background, fontWeight: '800', fontSize: 15 },
  secondary: { backgroundColor: palette.surface, borderWidth: 1, borderColor: palette.line },
  secondaryText: { color: palette.text },
  dim: { opacity: 0.55 },
  error: { color: palette.error, lineHeight: 21 },
  record: { borderTopWidth: 1, borderTopColor: palette.line, paddingTop: 10, gap: 5 },
});
