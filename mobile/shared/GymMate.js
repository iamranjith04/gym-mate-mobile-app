import React, { useEffect, useState } from 'react';
import {
  ActivityIndicator, Platform, Pressable, ScrollView, StatusBar, StyleSheet,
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
      const session = await request(registering ? '/gyms' : '/login', 'POST', registering
        ? { ...credentials, name, gym_name: gym }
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
    <Card title={registering ? 'Register your gym' : 'Sign in'}>
      {registering && (
        <>
          <Field label="Gym name" value={gym} onChangeText={setGym} />
          <Field label="Your name" value={name} onChangeText={setName} />
        </>
      )}
      <Field label="Email" value={email} onChangeText={setEmail}
        autoCapitalize="none" keyboardType="email-address" autoComplete="email" />
      <Field label="Password" value={password} onChangeText={setPassword} secureTextEntry />
      <Notice busy={busy} error={error} />
      <Button label={registering ? 'Create gym account' : 'Sign in'} onPress={submit} disabled={busy} />
      {variant === 'trainer' && (
        <Button label={registering ? 'Back to sign in' : 'Register a gym'} secondary disabled={busy}
          onPress={() => { setRegistering(!registering); setError(''); }} />
      )}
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
  const [details, setDetails] = useState('');
  const [trainerId, setTrainerId] = useState(null);
  const action = useAction();

  function save() {
    action.run(async () => {
      const member = await request('/members', 'POST', {
        role, name, email: email.trim(), password, details,
        trainer_id: role === 'trainee' ? trainerId : null,
      });
      onAdded(member);
      setName('');
      setEmail('');
      setPassword('');
      setDetails('');
      setTrainerId(null);
    }, 'Profile created.');
  }

  return (
    <Card title="Add a profile">
      <View style={styles.row}>
        {['trainer', 'trainee'].map(option => (
          <Button key={option} label={option === 'trainer' ? 'Trainer' : 'Trainee'}
            secondary={role !== option} onPress={() => setRole(option)} disabled={action.busy} />
        ))}
      </View>
      <Field label="Full name" value={name} onChangeText={setName} />
      <Field label="Email" value={email} onChangeText={setEmail} keyboardType="email-address" autoCapitalize="none" />
      <Field label="Sign-in password" value={password} onChangeText={setPassword} secureTextEntry />
      <Field label={role === 'trainee' ? 'Trainee details and goals' : 'Trainer details'}
        value={details} onChangeText={setDetails} multiline />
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
      <Button label="Create profile" onPress={save}
        disabled={action.busy || (role === 'trainee' && trainerId === null)} />
    </Card>
  );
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

export function GymMate({ variant, apiUrl }) {
  const [session, setSession] = useState(null);
  const [tab, setTab] = useState('plan');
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
          {!session ? <Login request={request} variant={variant} onLogin={setSession} /> : (
            <>
              <View style={styles.row}>
                <Text style={styles.label}>{session.user.name}</Text>
                <Button label="Sign out" secondary disabled={signOut.busy} onPress={() => signOut.run(async () => {
                  await request('/logout', 'POST');
                  setSession(null);
                  setTab('plan');
                })} />
              </View>
              <Notice {...signOut} />
              {session.user.role === 'trainee' ? (
                <>
                  <View style={styles.row}>
                    <Button label="Daily plan" secondary={tab !== 'plan'} onPress={() => setTab('plan')} />
                    <Button label="Progress" secondary={tab !== 'progress'} onPress={() => setTab('progress')} />
                  </View>
                  {tab === 'plan' ? <DailyPlan request={request} traineeId={session.user.id} />
                    : <History request={request} traineeId={session.user.id} canLog />}
                </>
              ) : <MemberList request={request} owner={session.user.role === 'owner'} />}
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
