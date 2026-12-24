// 由 scripts/contracts.py 生成
export type ActivityRecord = {
  event_id: string;
  event_type: "ACTIVITY_STARTED" | "ACTIVITY_INTERRUPTED" | "ACTIVITY_ENDED";
  scheduled_minute: number;
  priority: number;
  sequence_number: number;
  actor_id: string | null;
  target_id: string | null;
  location_id: string | null;
  payload: ActivityStop | ActivityStart;
  category: "business" | "control";
  world_version: number;
};

export type ActivityStart = {
  activity: "sleep" | "eat" | "work" | "chore" | "read" | "alone" | "wait" | "rest" | "talk" | "walk";
};

export type ActivityStop = {
  activity: "sleep" | "eat" | "work" | "chore" | "read" | "alone" | "wait" | "rest" | "talk" | "walk";
  elapsed: number;
};

export type Error = {
  code: string;
  detail: string;
};

export type Failure = {
  protocol_version: "1.0";
  sequence: number;
  world_version: number;
  run_id: string;
  branch_id: string;
  simulation_minute: number;
  message_type: "ERROR";
  payload: Error;
};

export type JsonValue = null | string | number | boolean | Array<JsonValue> | { [key: string]: JsonValue };

export type Person = {
  resident_id: string;
  name: string;
  physical: PhysicalState;
};

export type PhysicalState = {
  location_id: string | null;
  destination_id: string | null;
  movement_state: "idle" | "moving";
  current_activity: string;
  energy: number;
  hunger: number;
};

export type Record = {
  event_id: string;
  event_type: string;
  scheduled_minute: number;
  priority: number;
  sequence_number: number;
  actor_id: string | null;
  target_id: string | null;
  location_id: string | null;
  payload: { [key: string]: JsonValue };
  category: "business" | "control";
  world_version: number;
};

export type Resource = {
  resource_id: string;
  resource_type: string;
  room_id: string;
  capacity: number;
  holders: Array<string>;
  acquired_at: { [key: string]: number };
  release_at: { [key: string]: number };
};

export type Room = {
  room_id: string;
  room_type: "bedroom" | "public";
  display_name: string;
  capacity: number;
  owner_id: string | null;
  privacy_level: "private" | "public";
  occupants: Array<string>;
  connected_rooms: Array<string>;
  resources: Array<string>;
};

export type Snapshot = {
  protocol_version: "1.0";
  sequence: number;
  world_version: number;
  run_id: string;
  branch_id: string;
  simulation_minute: number;
  message_type: "WORLD_SNAPSHOT";
  payload: View;
};

export type Sync = {
  protocol_version: "1.0";
  sequence: number;
  world_version: number;
  run_id: string;
  branch_id: string;
  simulation_minute: number;
  message_type: "SIMULATION_STATUS" | "TIME_SYNC" | "HEARTBEAT";
  payload: Time;
};

export type Time = {
  absolute_minute: number;
  day: number;
  hour: number;
  minute: number;
  speed: number;
  status: "ready" | "running" | "paused" | "finished";
};

export type Update = {
  protocol_version: "1.0";
  sequence: number;
  world_version: number;
  run_id: string;
  branch_id: string;
  simulation_minute: number;
  message_type: "WORLD_EVENT";
  event_type: "ACTIVITY_STARTED" | "ACTIVITY_INTERRUPTED" | "ACTIVITY_ENDED" | string;
  payload: ActivityRecord | Record;
};

export type View = {
  world_id: string;
  time: Time;
  residents: { [key: string]: Person };
  rooms: { [key: string]: Room };
  resources: { [key: string]: Resource };
};

export type Message = Snapshot | Update | Sync | Failure;
