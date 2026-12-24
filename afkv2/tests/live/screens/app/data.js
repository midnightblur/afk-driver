export const carriers = ["North Freight", "Blue Line", "City Bikes", "Harbour Trucks"];
export const zones = ["Old town", "Port", "Airport"];

export const drivers = [{ id: "1", name: "Mia Berg", zones: ["Port"] }];

export const routes = [
  {
    id: "1", name: "Morning round", carriers: ["North Freight"],
    stops: [
      { id: "s1", name: "Depot", x: 40, y: 60 },
      { id: "s2", name: "Harbour", x: 260, y: 40 },
      { id: "s3", name: "Market", x: 450, y: 180 },
    ],
    lines: [{ from: "s1", to: "s2" }],
  },
];
