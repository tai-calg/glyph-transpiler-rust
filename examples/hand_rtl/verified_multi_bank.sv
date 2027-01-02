// Independent conventional RTL reference: dual-read 4x4 and single-read 3x3.
// Same full state output and equal-data reset contract as generated design.
module glyph_clocked_compact(input logic clk,input logic [13:0] inputs,
    output logic [38:0] state,output logic valid_code);
  logic [1:0] cursor;
  logic [3:0] A[0:3];
  logic [2:0] B[0:2];
  logic [3:0] qa,qb;
  logic [2:0] qc;
  assign valid_code=1'b1;
  assign state[2:0]={cursor[0],cursor};
  for(genvar i=0;i<4;i=i+1) assign state[3+4*i+:4]=A[i];
  assign state[22:19]=qa;
  assign state[26:23]=qb;
  for(genvar i=0;i<3;i=i+1) assign state[27+3*i+:3]=B[i];
  assign state[38:36]=qc;
  always_ff @(posedge clk) begin
    if(inputs[0]) cursor<=0;
    else begin
      if(inputs[1]) cursor<=cursor+2'd1;
      if(inputs[2]) A[cursor]<=inputs[10:7];
      if(inputs[3]) qa<=A[cursor];
      if(inputs[4]) qb<=A[cursor+2'd1];
      if(cursor!=2'd3) begin
        if(inputs[5]) B[cursor]<=inputs[13:11];
        if(inputs[6]) qc<=B[cursor];
      end
    end
  end
endmodule
